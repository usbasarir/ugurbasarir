// Kanal Paneli: yerel Mac uygulaması.
// Python sunucusunu arka planda başlatır, paneli kendi penceresinde (WebKit) gösterir, ⌘Q ile ikisini birlikte kapatır.
// mac/uygulama-kur.sh bu dosyayı Xcode'un swiftc derleyicisiyle derler (-parse-as-library).
import AppKit
import WebKit

let PORT = 8787
let BASE = URL(string: "http://127.0.0.1:\(PORT)")!

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate, WKScriptMessageHandler {
    var window: NSWindow!
    var web: WKWebView!
    var server: Process?
    var quitting = false
    var waitTries = 0

    var repo: String {
        (Bundle.main.object(forInfoDictionaryKey: "KanalRepo") as? String)
            ?? (NSHomeDirectory() + "/Desktop/Youtube/kanal-paneli")
    }
    var logPath: String { repo + "/data/uygulama.log" }

    // MARK: - Açılış

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        let cfg = WKWebViewConfiguration()
        cfg.applicationNameForUserAgent = "KanalPaneliApp"
        cfg.userContentController.add(self, name: "app")
        web = WKWebView(frame: .zero, configuration: cfg)
        web.uiDelegate = self
        web.navigationDelegate = self
        web.allowsBackForwardNavigationGestures = false

        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 900),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Kanal Paneli"
        window.minSize = NSSize(width: 900, height: 600)
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("KanalPaneliAnaPencere")
        window.isReleasedWhenClosed = false
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        showMessage("Açılıyor…", "Panel hazırlanıyor.")
        startup()
    }

    /// Arka planda açık kalmış eski bir sunucu (eski sürüm ya da demo) varsa kapatır; her açılışta güncelleyip
    /// (git pull) yeni sunucuyu başlatır. Böylece uygulama hiçbir zaman eski sürümde kalmaz.
    func startup() {
        status { ok, demo in
            if !ok { self.launchServer(); return }
            self.showMessage("Açılıyor…", demo ? "Arka planda açık kalmış demo sunucusu kapatılıyor."
                                               : "Güncelleniyor: eski sunucu kapatılıp yeni sürüm başlatılıyor.")
            self.stopForeignServer()
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 2_000_000_000)
                self.launchServer()
            }
        }
    }

    func status(_ done: @escaping (Bool, Bool) -> Void) {
        var req = URLRequest(url: BASE.appendingPathComponent("api/status"))
        req.timeoutInterval = 1.5
        URLSession.shared.dataTask(with: req) { data, resp, _ in
            let ok = (resp as? HTTPURLResponse)?.statusCode == 200
            var demo = false
            if let data = data, let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                demo = (obj["demo"] as? Bool) ?? false
            }
            Task { @MainActor in done(ok, demo) }
        }.resume()
    }

    func stopForeignServer() {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/sh")
        p.arguments = ["-c", "curl -fs -X POST http://127.0.0.1:\(PORT)/api/shutdown >/dev/null 2>&1; sleep 1; "
                       + "lsof -ti tcp:\(PORT) | xargs kill 2>/dev/null; true"]
        try? p.run()
        p.waitUntilExit()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        window.makeKeyAndOrderFront(nil)
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        quitting = true
        if let p = server, p.isRunning {
            p.terminate()
            p.waitUntilExit()
        }
    }

    // MARK: - Sunucu

    func ping(_ done: @escaping (Bool) -> Void) {
        var req = URLRequest(url: BASE.appendingPathComponent("api/status"))
        req.timeoutInterval = 1.5
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            let ok = (resp as? HTTPURLResponse)?.statusCode == 200
            Task { @MainActor in done(ok) }
        }.resume()
    }

    func launchServer() {
        let fm = FileManager.default
        guard (try? fm.contentsOfDirectory(atPath: repo)) != nil,
              fm.isReadableFile(atPath: repo + "/baslat.command") else {
            showPermissionHelp()
            return
        }
        try? fm.createDirectory(atPath: repo + "/data", withIntermediateDirectories: true)
        if !fm.fileExists(atPath: logPath) { fm.createFile(atPath: logPath, contents: nil) }
        let log = FileHandle(forWritingAtPath: logPath)
        log?.seekToEndOfFile()
        log?.write("\n--- \(Date()) Kanal Paneli açılıyor ---\n".data(using: .utf8)!)

        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/zsh")
        // -il: Terminal'deki PATH gelsin (python, claude, codex bulunsun)
        p.arguments = ["-ilc", "cd \(shellQuote(repo)) && { git pull -q --ff-only || true; } && exec ./baslat.command --no-browser"]
        p.standardInput = FileHandle.nullDevice
        p.standardOutput = log ?? FileHandle.nullDevice
        p.standardError = log ?? FileHandle.nullDevice
        p.terminationHandler = { proc in
            let code = proc.terminationStatus
            Task { @MainActor in self.serverExited(code) }
        }
        do {
            try p.run()
            server = p
            waitTries = 0
            showMessage("Açılıyor…", "Güncelleniyor ve başlatılıyor. İlk açılışta paketler kurulduğu için birkaç dakika sürebilir.")
            waitForServer()
        } catch {
            showError("Sunucu başlatılamadı: \(error.localizedDescription)")
        }
    }

    func waitForServer() {
        ping { ok in
            if ok { self.loadPanel(); return }
            guard let p = self.server, p.isRunning else { return }
            self.waitTries += 1
            if self.waitTries > 600 { self.showError("Panel 10 dakikada açılmadı."); return }
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 1_000_000_000)
                self.waitForServer()
            }
        }
    }

    func serverExited(_ code: Int32) {
        if quitting { return }
        showError("Sunucu kapandı (kod \(code)).")
    }

    func loadPanel() {
        // Güncellemeden sonra eski sayfa görünmesin: önbelleği temizle, sonra yükle
        let types: Set<String> = [WKWebsiteDataTypeDiskCache, WKWebsiteDataTypeMemoryCache]
        WKWebsiteDataStore.default().removeData(ofTypes: types, modifiedSince: .distantPast) {
            self.web.load(URLRequest(url: BASE, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData))
        }
    }

    // MARK: - Mesaj sayfaları

    func page(_ body: String) -> String {
        """
        <!doctype html><html><head><meta charset="utf-8"><meta name="color-scheme" content="light dark">
        <style>
        body{font:15px/1.55 -apple-system,BlinkMacSystemFont,sans-serif;margin:0;height:100vh;display:grid;place-items:center;
             background:#f5f5f7;color:#1d1d1f;-webkit-user-select:text}
        @media (prefers-color-scheme:dark){body{background:#161618;color:#f5f5f7} pre{background:#1f1f22!important}}
        .box{max-width:720px;padding:32px;text-align:center}
        h1{font-size:24px;margin:0 0 8px;letter-spacing:-.02em}
        p{color:#8e8e93;margin:6px 0}
        pre{text-align:left;font:12px/1.5 ui-monospace,Menlo,monospace;background:#fff;border-radius:12px;padding:14px;
            max-height:46vh;overflow:auto;white-space:pre-wrap}
        a.btn{display:inline-block;margin:14px 6px 0;padding:8px 18px;border-radius:9px;background:#0a84ff;color:#fff;
              text-decoration:none;font-weight:600}
        a.btn.ghost{background:transparent;color:#0a84ff}
        .sp{width:28px;height:28px;margin:0 auto 18px;border:3px solid rgba(128,128,128,.25);border-top-color:#0a84ff;
            border-radius:50%;animation:s .8s linear infinite}@keyframes s{to{transform:rotate(360deg)}}
        </style></head><body><div class="box">\(body)</div></body></html>
        """
    }

    func showMessage(_ title: String, _ text: String) {
        web.loadHTMLString(page("<div class=sp></div><h1>\(esc(title))</h1><p>\(esc(text))</p>"), baseURL: nil)
    }

    func showError(_ text: String) {
        let tail = (try? String(contentsOfFile: logPath, encoding: .utf8))
            .map { $0.split(separator: "\n", omittingEmptySubsequences: false).suffix(40).joined(separator: "\n") } ?? ""
        web.loadHTMLString(page("""
            <h1>Kanal Paneli açılamadı</h1><p>\(esc(text))</p>
            <p>Aşağıdaki kaydı Claude'a gönderirsen düzeltir.</p><pre>\(esc(tail))</pre>
            <a class=btn href="kanal://retry">Tekrar dene</a><a class="btn ghost" href="kanal://log">Kayıt dosyasını göster</a>
            """), baseURL: nil)
    }

    func showPermissionHelp() {
        web.loadHTMLString(page("""
            <h1>Masaüstü izni gerekiyor</h1>
            <p>Kanal Paneli, Masaüstü'ndeki <b>kanal-paneli</b> klasörüne erişemiyor.</p>
            <p>Açılacak ayarda <b>+</b> düğmesine bas, Uygulamalar klasöründen <b>Kanal Paneli</b>'ni seç ve anahtarını aç.
            Sonra uygulamayı kapatıp (⌘Q) yeniden aç.</p>
            <a class=btn href="kanal://fda">Ayarları aç</a><a class="btn ghost" href="kanal://retry">Tekrar dene</a>
            """), baseURL: nil)
    }

    func esc(_ s: String) -> String {
        s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
    }

    func shellQuote(_ s: String) -> String { "'" + s.replacingOccurrences(of: "'", with: "'\\''") + "'" }

    // MARK: - WebKit

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.allow); return }
        if url.scheme == "kanal" {
            decisionHandler(.cancel)
            switch url.host ?? "" {
            case "fda":
                NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles")!)
                NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL])
            case "log":
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: logPath)])
            default:
                showMessage("Açılıyor…", "Yeniden deneniyor.")
                startup()
            }
            return
        }
        let local = url.host == "127.0.0.1" || url.host == "localhost" || url.scheme == "about" || url.scheme == "data"
        if local { decisionHandler(.allow) } else { NSWorkspace.shared.open(url); decisionHandler(.cancel) }
    }

    // target="_blank" bağlantıları varsayılan tarayıcıda aç
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url { NSWorkspace.shared.open(url) }
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let a = NSAlert(); a.messageText = message; a.addButton(withTitle: "Tamam")
        a.beginSheetModal(for: window) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let a = NSAlert(); a.messageText = message
        a.addButton(withTitle: "Tamam"); a.addButton(withTitle: "Vazgeç")
        a.beginSheetModal(for: window) { r in completionHandler(r == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let a = NSAlert(); a.messageText = prompt
        let f = NSTextField(frame: NSRect(x: 0, y: 0, width: 300, height: 24)); f.stringValue = defaultText ?? ""
        a.accessoryView = f
        a.addButton(withTitle: "Tamam"); a.addButton(withTitle: "Vazgeç")
        a.beginSheetModal(for: window) { r in completionHandler(r == .alertFirstButtonReturn ? f.stringValue : nil) }
    }

    // <input type="file"> (client_secret.json seçmek için)
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = true
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.beginSheetModal(for: window) { r in completionHandler(r == .OK ? panel.urls : nil) }
    }

    // Sayfadaki "Uygulamayı kapat" düğmesi
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        if (message.body as? String) == "quit" { NSApp.terminate(nil) }
    }

    // MARK: - Menü

    @objc func reloadPage(_ sender: Any?) {
        ping { ok in if ok { self.loadPanel() } else { self.launchServer() } }
    }

    @objc func openInBrowser(_ sender: Any?) { NSWorkspace.shared.open(BASE) }

    @objc func showLog(_ sender: Any?) {
        NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: logPath)])
    }

    func buildMenu() {
        let main = NSMenu()

        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Kanal Paneli Hakkında",
                        action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Kanal Paneli'ni Gizle", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Kanal Paneli'nden Çık", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        addSubmenu(appMenu, to: main)

        let edit = NSMenu(title: "Düzenle")
        edit.addItem(withTitle: "Geri Al", action: Selector(("undo:")), keyEquivalent: "z")
        let redo = edit.addItem(withTitle: "Yinele", action: Selector(("redo:")), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(.separator())
        edit.addItem(withTitle: "Kes", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Kopyala", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Yapıştır", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Tümünü Seç", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        addSubmenu(edit, to: main)

        let view = NSMenu(title: "Görünüm")
        view.addItem(withTitle: "Yenile", action: #selector(reloadPage(_:)), keyEquivalent: "r").target = self
        view.addItem(withTitle: "Tarayıcıda Aç", action: #selector(openInBrowser(_:)), keyEquivalent: "").target = self
        view.addItem(withTitle: "Kayıt Dosyasını Göster", action: #selector(showLog(_:)), keyEquivalent: "").target = self
        addSubmenu(view, to: main)

        let win = NSMenu(title: "Pencere")
        win.addItem(withTitle: "Küçült", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        win.addItem(withTitle: "Kapat", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        addSubmenu(win, to: main)
        NSApp.windowsMenu = win

        NSApp.mainMenu = main
    }

    func addSubmenu(_ menu: NSMenu, to main: NSMenu) {
        let item = NSMenuItem()
        item.submenu = menu
        main.addItem(item)
    }
}

@main
enum KanalPaneliMain {
    @MainActor
    static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.setActivationPolicy(.regular)
        withExtendedLifetime(delegate) { app.run() }
    }
}
