using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Threading;

namespace YTSeeYou
{
    /// <summary>
    /// Starts Tor Browser and opens muted tabs in it. Blocking and not thread safe: use from one worker at a time.
    /// </summary>
    public sealed class TorSession : IDisposable
    {
        // Marionette changes some preferences for test runs, including switching off automatic updates.
        // Put them back right away, since they would otherwise stay in the user's profile, and keep
        // later starts from applying them. The variable would reopen the control port after a restart.
        private const string RestorePrefsScript = @"
            const { RecommendedPreferences } = ChromeUtils.importESModule(
                'chrome://remote/content/shared/RecommendedPreferences.sys.mjs');
            if (RecommendedPreferences.isInitialized) RecommendedPreferences.restoreAllPreferences();
            Services.prefs.clearUserPref('remote.prefs.recommended.applied');
            Services.prefs.setBoolPref('remote.prefs.recommended', false);
            Services.env.set('MOZ_MARIONETTE', '');
            Services.prefs.savePrefFile(null);
            return true;";

        // Returns '' once Tor is connected, otherwise the name of the current stage.
        private const string TorStageScript = @"
            let module;
            try { module = ChromeUtils.importESModule('moz-src:///toolkit/modules/TorConnect.sys.mjs'); }
            catch (e) { module = ChromeUtils.importESModule('resource://gre/modules/TorConnect.sys.mjs'); }
            const { TorConnect } = module;
            return TorConnect.shouldShowTorConnect ? String(TorConnect.stageName || 'Unknown') : '';";

        // The tab is muted while still blank, so the video can never make a sound first.
        private const string OpenMutedTabScript = @"
            const [url, select] = arguments;
            const win = Services.wm.getMostRecentWindow('navigator:browser');
            const tab = win.gBrowser.addTab('about:blank', {
                triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal(),
                inBackground: true,
            });
            const browser = tab.linkedBrowser;
            if (!browser.audioMuted) tab.toggleMuteAudio();
            if (!browser.audioMuted) { win.gBrowser.removeTab(tab); return false; }
            browser.loadURI(Services.io.newURI(url), {
                triggeringPrincipal: Services.scriptSecurityManager.createNullPrincipal({}),
            });
            if (select) { win.gBrowser.selectedTab = tab; }
            return true;";

        private const string StopMarionetteScript = @"
            const { Marionette } = ChromeUtils.importESModule(
                'chrome://remote/content/components/Marionette.sys.mjs');
            // Delayed, because the session has to be ended before the server stops.
            Services.wm.getMostRecentWindow('navigator:browser').setTimeout(() => Marionette.uninit(), 500);
            return true;";

        private static readonly TimeSpan StartTimeout = TimeSpan.FromSeconds(90);
        private static readonly TimeSpan ExitGrace = TimeSpan.FromSeconds(10);
        private static readonly TimeSpan TorTimeout = TimeSpan.FromMinutes(5);

        private MarionetteClient _client;
        private string _startedExe;

        /// <summary>Opens every link in its own muted tab, starting Tor Browser first if needed.</summary>
        public void OpenMutedTabs(string exe, IList<string> urls, Action<string> report, CancellationToken cancel)
        {
            try
            {
                EnsureConnected(exe, report);
                cancel.ThrowIfCancellationRequested();
                SelectAnyWindow();
                WaitForTor(report, cancel);
                for (int i = 0; i < urls.Count; i++)
                {
                    cancel.ThrowIfCancellationRequested();
                    report($"กำลังเปิดแท็บ {i + 1}/{urls.Count} ...");
                    if (!true.Equals(_client.Execute(OpenMutedTabScript, urls[i], i == 0)))
                        throw new UserException("ปิดเสียงแท็บไม่สำเร็จ จึงหยุดเปิดแท็บ");
                    if (i < urls.Count - 1) cancel.WaitHandle.WaitOne(500);
                }
            }
            catch (Exception e) when (e is IOException || e is SocketException)
            {
                Disconnect();
                throw new UserException("การเชื่อมต่อกับ Tor Browser หลุด (อาจถูกปิดไปแล้ว) กรุณาลองใหม่", e);
            }
            catch (MarionetteException e)
            {
                Disconnect();
                throw new UserException("Tor Browser ไม่ยอมรับคำสั่ง อาจเป็นเพราะเวอร์ชันเปลี่ยนไป\n\n" + e.Message, e);
            }
        }

        // Deliberately not cancellable: once the browser has started, its preferences must be restored.
        private void EnsureConnected(string exe, Action<string> report)
        {
            bool running = TorBrowserInstall.IsRunning(exe);
            bool startedHere = string.Equals(_startedExe, exe, StringComparison.OrdinalIgnoreCase);
            if (_client != null && running && startedHere) return;
            Disconnect();

            if (running && !(startedHere && IsPortInUse()))
                throw new UserException("Tor Browser เปิดอยู่แล้ว กรุณาปิดก่อน แล้วกดเปิดใหม่อีกครั้ง\n" +
                    "(โปรแกรมปิดเสียงแท็บได้เฉพาะ Tor Browser ที่เปิดจากโปรแกรมนี้)");

            if (!running)
            {
                if (IsPortInUse())
                    throw new UserException($"พอร์ต {MarionetteClient.DefaultPort} ถูกโปรแกรมอื่นใช้อยู่ กรุณาปิดโปรแกรมนั้นก่อน");
                report("กำลังเปิด Tor Browser ...");
                TorBrowserInstall.Start(exe);
                _startedExe = exe;
            }

            DateTime started = DateTime.UtcNow;
            while (!IsPortInUse())
            {
                TimeSpan waited = DateTime.UtcNow - started;
                if (waited > StartTimeout || (waited > ExitGrace && !TorBrowserInstall.IsRunning(exe)))
                    throw new UserException("Tor Browser ไม่ตอบสนอง กรุณาปิด Tor Browser แล้วลองใหม่");
                Thread.Sleep(300);
            }
            Connect(60000);
        }

        // One session is kept for as long as we are connected: starting another one would wait for the
        // current tab to finish loading. The browser ends the session itself when the connection closes.
        private void Connect(int timeoutMs)
        {
            _client = new MarionetteClient(timeoutMs: timeoutMs);
            try
            {
                _client.Send("WebDriver:NewSession",
                    new Dictionary<string, object> { ["unhandledPromptBehavior"] = "ignore" });
                SelectAnyWindow();
                _client.Execute(RestorePrefsScript);
            }
            catch
            {
                Disconnect();
                throw;
            }
        }

        // The window used last time may have been closed, so pick one that exists now.
        private void SelectAnyWindow()
        {
            object reply = _client.Send("WebDriver:GetWindowHandles");
            if (reply is Dictionary<string, object> d && d.TryGetValue("value", out object value)) reply = value;
            object handle = (reply as object[])?.FirstOrDefault()
                ?? throw new UserException("ไม่พบหน้าต่างของ Tor Browser กรุณาปิด Tor Browser แล้วลองใหม่");
            _client.Send("WebDriver:SwitchToWindow",
                new Dictionary<string, object> { ["handle"] = handle, ["focus"] = false });
            _client.Send("Marionette:SetContext", new Dictionary<string, object> { ["value"] = "chrome" });
        }

        private void WaitForTor(Action<string> report, CancellationToken cancel)
        {
            DateTime deadline = DateTime.UtcNow + TorTimeout;
            while (true)
            {
                cancel.ThrowIfCancellationRequested();
                string stage = _client.Execute(TorStageScript) as string;
                if (stage == "") return;
                if (DateTime.UtcNow > deadline)
                    throw new UserException("เชื่อมต่อเครือข่าย Tor ไม่สำเร็จภายใน 5 นาที");
                report(stage == "Bootstrapping" || stage == "Loading"
                    ? "กำลังเชื่อมต่อเครือข่าย Tor ..."
                    : "กรุณากดปุ่ม Connect ในหน้าต่าง Tor Browser");
                cancel.WaitHandle.WaitOne(1000);
            }
        }

        private static bool IsPortInUse() =>
            IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners()
                .Any(p => p.Port == MarionetteClient.DefaultPort);

        private void Disconnect()
        {
            _client?.Dispose();
            _client = null;
        }

        /// <summary>Closes the control port so nothing else can use it. Tor Browser and its tabs stay open.</summary>
        public void Dispose()
        {
            if (_startedExe == null || !TorBrowserInstall.IsRunning(_startedExe)) { Disconnect(); return; }
            try
            {
                if (_client == null)
                {
                    if (!IsPortInUse()) return;
                    Connect(3000);
                }
                _client.TimeoutMs = 3000;
                SelectAnyWindow();
                _client.Execute(StopMarionetteScript);
                _client.Send("WebDriver:DeleteSession");
            }
            catch (Exception e) when (e is IOException || e is SocketException || e is MarionetteException || e is UserException)
            {
                // The browser went away or stopped answering; the port closes when it exits.
            }
            Disconnect();
            _startedExe = null;
        }
    }
}
