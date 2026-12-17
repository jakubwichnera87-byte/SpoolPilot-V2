using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class Dashboard : Form
{
    private readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
    private readonly bool verify;
    private Process server;
    private bool closing;
    private int result = 1;

    private Dashboard(bool verify)
    {
        this.verify = verify;
        Text = "SpoolPilot V2";
        StartPosition = FormStartPosition.CenterScreen;
        Size = new Size(1180, 820);
        MinimumSize = new Size(500, 480);
        Controls.Add(view);
        Shown += Start;
        FormClosing += (s, e) => closing = true;
    }

    private void Fail(string message)
    {
        if (closing) return;
        closing = true;
        result = 1;
        if (verify) Console.Error.WriteLine(message);
        else MessageBox.Show(this, message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
        Close();
    }

    private string ReadAccessCode()
    {
        using (var prompt = new Form { Text = "Bambu LAN", StartPosition = FormStartPosition.CenterParent,
            ClientSize = new Size(380, 135), FormBorderStyle = FormBorderStyle.FixedDialog,
            MinimizeBox = false, MaximizeBox = false }) {
            var code = new TextBox { UseSystemPasswordChar = true, MaxLength = 128, Left = 16, Top = 43, Width = 348 };
            var ok = new Button { Text = "Połącz", DialogResult = DialogResult.OK,
                                  Left = 179, Top = 83, Width = 90, Enabled = false };
            var cancel = new Button { Text = "Anuluj", DialogResult = DialogResult.Cancel,
                                      Left = 274, Top = 83, Width = 90 };
            code.TextChanged += (s,e) => ok.Enabled = System.Text.RegularExpressions.Regex.IsMatch(code.Text, "^[!-~]+$");
            prompt.Controls.Add(new Label { Left = 16, Top = 16, Width = 340, Text = "Kod dostępu LAN z ekranu drukarki" });
            prompt.Controls.Add(code);
            prompt.Controls.Add(ok);
            prompt.Controls.Add(cancel);
            prompt.AcceptButton = ok;
            prompt.CancelButton = cancel;
            return prompt.ShowDialog(this) == DialogResult.OK ? code.Text : null;
        }
    }

    private async void Start(object sender, EventArgs args)
    {
        try {
            bool lan = !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("SPOOL_HOST"));
            string profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                          "SpoolPilot-V2", "WebView2");
            if (verify) {
                string db = Environment.GetEnvironmentVariable("SPOOL_DB");
                if (string.IsNullOrEmpty(db) || !File.Exists(db))
                    throw new InvalidOperationException("Test wymaga osobnej bazy SPOOL_DB.");
                profile = Path.Combine(Path.GetDirectoryName(Path.GetFullPath(db)), "TestWebView2");
            }
            var runtime = await CoreWebView2Environment.CreateAsync(null, profile);
            if (closing) return;
            await view.EnsureCoreWebView2Async(runtime);
            if (closing) return;
            string root = AppDomain.CurrentDomain.BaseDirectory;
            var options = new ProcessStartInfo(Path.Combine(root, "SpoolPilot-V2.exe"),
                                                 "--desktop --port " + (verify ? "0" : "8090")) {
                WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true
            };
            string accessCode = null;
            if (lan) {
                if (string.IsNullOrEmpty(options.EnvironmentVariables["SPOOL_SERIAL"]) ||
                    !File.Exists(options.EnvironmentVariables["SPOOL_CERT"]))
                    throw new InvalidOperationException("Sprawdź SPOOL_SERIAL i ścieżkę SPOOL_CERT.");
                options.EnvironmentVariables["SPOOL_CERT"] = Path.GetFullPath(options.EnvironmentVariables["SPOOL_CERT"]);
                accessCode = ReadAccessCode();
                if (accessCode == null) { result = 0; Close(); return; }
            }
            server = Process.Start(options);
            if (lan) {
                byte[] bytes = System.Text.Encoding.ASCII.GetBytes(accessCode + "\n");
                accessCode = null;
                try {
                    server.StandardInput.BaseStream.Write(bytes, 0, bytes.Length);
                    server.StandardInput.BaseStream.Flush();
                } finally { Array.Clear(bytes, 0, bytes.Length); }
            }
            server.BeginErrorReadLine();
            var ready = server.StandardOutput.ReadLineAsync();
            if (await Task.WhenAny(ready, Task.Delay(20000)) != ready)
                throw new TimeoutException("Serwer nie odpowiedział.");
            if (closing) return;
            string line = await ready;
            const string prefix = "SpoolPilot V2 - http://127.0.0.1:";
            if (line == null || !line.StartsWith(prefix, StringComparison.Ordinal) ||
                !ushort.TryParse(line.Substring(prefix.Length), out ushort port) || port == 0)
                throw new InvalidOperationException("Nie udało się uruchomić serwera. Sprawdź port 8090 i konfigurację LAN.");
            var home = new Uri("http://127.0.0.1:" + port + "/");
            var core = view.CoreWebView2;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsWebMessageEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.NavigationStarting += (s, e) => e.Cancel = e.Uri != home.AbsoluteUri;
            core.NewWindowRequested += (s, e) => e.Handled = true;
            core.PermissionRequested += (s, e) => e.State = CoreWebView2PermissionState.Deny;
            var watchdog = new Timer { Interval = 500 };
            watchdog.Tick += (s, e) => {
                if (!closing && server.HasExited) Fail("Serwer zakończył pracę. Uruchom ponownie SpoolPilot V2.");
            };
            FormClosed += (s, e) => watchdog.Dispose();
            watchdog.Start();
            if (verify) core.NavigationCompleted += CheckPage;
            core.Navigate(home.AbsoluteUri);
            result = verify ? 1 : 0;
        } catch (WebView2RuntimeNotFoundException) {
            Fail("Zainstaluj Microsoft Edge WebView2 Runtime lub użyj SpoolPilot-V2.exe --browser.");
        } catch (Exception ex) {
            Fail(ex.Message);
        }
    }

    private async void CheckPage(object sender, CoreWebView2NavigationCompletedEventArgs args)
    {
        try {
            if (!args.IsSuccess) throw new Exception(args.WebErrorStatus.ToString());
            for (int i = 0; i < 120 && !closing; i++) {
                string ready = await view.CoreWebView2.ExecuteScriptAsync(
                    "document.querySelector('#items article')?.innerText.includes('620.15 g') && !!document.querySelector('#add').onclick");
                if (ready == "true") {
                    string opened = await view.CoreWebView2.ExecuteScriptAsync(
                        "document.querySelector('#log').click(); !document.querySelector('#history').hidden");
                    if (opened != "true") throw new Exception("History unavailable");
                    result = 0;
                    Close();
                    return;
                }
                await Task.Delay(200);
            }
            Fail("Inventory did not load in WebView2.");
        } catch (Exception ex) { Fail(ex.Message); }
    }

    private void StopServer()
    {
        if (server == null) return;
        using (server) {
            if (server.HasExited) return;
            server.StandardInput.Close();
            if (!server.WaitForExit(8000)) {
                result = 1;
                server.Kill();
                server.WaitForExit(5000);
            }
        }
    }

    [STAThread]
    public static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        using (var app = new Dashboard(args.Length == 1 && args[0] == "--verify")) {
            try { Application.Run(app); }
            finally { app.StopServer(); }
            return app.result;
        }
    }
}
