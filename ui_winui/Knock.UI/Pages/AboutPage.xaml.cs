using System;
using System.Diagnostics;
using System.IO;
using System.Threading.Tasks;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Dispatching;
using Knock.UI.State;
using Knock.UI.Services;
using Windows.ApplicationModel.DataTransfer;

namespace Knock.UI.Pages;

public sealed partial class AboutPage : Page, IBackendRefreshable
{
    private readonly PrototypeState _state = PrototypeState.Current;
    private bool _initializing = true;
    private readonly DispatcherQueueTimer _updateRefreshTimer;
    private bool _polling;

    public AboutPage()
    {
        InitializeComponent();
        ApplyLocalization();
        ThemeCombo.SelectedIndex = _state.ThemeSelection;
        LanguageCombo.SelectedIndex = LanguageIndex(_state.LanguagePreference);
        _initializing = false;
        _updateRefreshTimer = DispatcherQueue.CreateTimer();
        _updateRefreshTimer.Interval = TimeSpan.FromSeconds(3);
        _updateRefreshTimer.Tick += async (_, _) =>
        {
            if (_polling || MainWindow.CurrentWindow is null) return;
            _polling = true;
            try
            {
                await MainWindow.CurrentWindow.ReloadAsync();
            }
            finally { _polling = false; }
            _updateRefreshTimer.Interval = _state.Update.DownloadStatus is "preparing" or "downloading"
                ? TimeSpan.FromSeconds(1) : TimeSpan.FromSeconds(3);
        };
        Loaded += (_, _) => _updateRefreshTimer.Start();
        Unloaded += (_, _) => _updateRefreshTimer.Stop();
    }

    private void ThemeCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_initializing || ThemeCombo is null) return;
        _state.ThemeSelection = ThemeCombo.SelectedIndex;
        ElementTheme theme = ThemeCombo.SelectedIndex switch
        {
            1 => ElementTheme.Light,
            2 => ElementTheme.Dark,
            _ => ElementTheme.Default
        };
        MainWindow.CurrentWindow?.SetAppTheme(theme);
    }

    private static int LanguageIndex(string pref) => pref switch
    {
        "zh-CN" => 1,
        "en-US" => 2,
        _ => 0
    };

    private async void LanguageCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_initializing || LanguageCombo is null) return;
        var selected = (LanguageCombo.SelectedItem as ComboBoxItem)?.Tag?.ToString() ?? "auto";
        var window = MainWindow.CurrentWindow;
        if (window is not null)
            await window.RunCommandAsync("set_language", new { language = selected });
    }

    private void ApplyLocalization()
    {
        PageTitleText.Text = Loc.T("about.title");
        PrefsSectionHeader.Text = Loc.T("about.prefs_header");
        ThemeCard.Header = Loc.T("about.theme_header");
        ThemeCard.Description = Loc.T("about.theme_desc");
        ThemeSystemItem.Content = Loc.T("about.theme_system");
        ThemeLightItem.Content = Loc.T("about.theme_light");
        ThemeDarkItem.Content = Loc.T("about.theme_dark");
        LanguageCard.Header = Loc.T("about.language_header");
        LanguageCard.Description = Loc.T("about.language_desc");
        LangAutoItem.Content = Loc.T("about.language_auto");
        LangZhCnItem.Content = Loc.T("about.language_zh_cn");
        LangEnUsItem.Content = Loc.T("about.language_en_us");
        MaintSectionHeader.Text = Loc.T("about.maint_header");
        AutoDownloadCard.Header = Loc.T("about.auto_download_header");
        AutoDownloadCard.Description = Loc.T("about.auto_download_desc");
        AutoDownloadToggle.OnContent = Loc.T("common.on");
        AutoDownloadToggle.OffContent = Loc.T("common.off");
        CheckUpdateCard.Header = Loc.T("about.check_update_header");
        CheckUpdateCard.Description = Loc.T("about.check_update_desc");
        CheckUpdateButton.Content = Loc.T("about.check_update_btn");
        DownloadUpdateButton.Content = Loc.T("about.download_update_btn");
        CancelDownloadButton.Content = Loc.T("about.cancel_download_btn");
        InstallUpdateButton.Content = Loc.T("about.install_update_btn");
        CopyDiagCard.Header = Loc.T("about.copy_diag_header");
        CopyDiagCard.Description = Loc.T("about.copy_diag_desc");
        CopyDiagnosticsButton.Content = Loc.T("about.copy_diag_btn");
        GenDiagCard.Header = Loc.T("about.gen_diag_header");
        GenDiagCard.Description = Loc.T("about.gen_diag_desc");
        GenerateDiagnosticsButton.Content = Loc.T("about.gen_diag_btn");
    }

    public void RefreshFromState()
    {
        var u = _state.Update;
        var current = string.IsNullOrWhiteSpace(u.CurrentVersion) ? Loc.T("common.unknown") : u.CurrentVersion;
        _initializing = true;
        ApplyLocalization();
        VersionLine.Text = Loc.F("about.version_fmt", current);
        var themeIdx = _state.ThemeSelection;
        ThemeCombo.SelectedIndex = -1;
        ThemeCombo.SelectedIndex = themeIdx;
        var langIdx = LanguageIndex(_state.LanguagePreference);
        LanguageCombo.SelectedIndex = -1;
        LanguageCombo.SelectedIndex = langIdx;
        AutoDownloadToggle.IsOn = u.AutoDownloadUpdates;
        _initializing = false;

        bool downloading = u.DownloadStatus is "preparing" or "downloading";
        bool installing = u.DownloadStatus == "installing";
        bool available = u.LastCheckResult == "update_available";
        bool latest = u.LastCheckResult is "no_update" or "current_newer_than_latest";

        // Never render disabled actions for an unavailable state.
        CheckUpdateButton.Visibility = downloading || installing ? Visibility.Collapsed : Visibility.Visible;
        CheckUpdateButton.IsEnabled = u.LastCheckResult != "checking";
        DownloadUpdateButton.Visibility = available && !downloading && !installing
            && !u.ReadyToInstall ? Visibility.Visible : Visibility.Collapsed;
        DownloadUpdateButton.IsEnabled = DownloadUpdateButton.Visibility == Visibility.Visible;
        CancelDownloadButton.Visibility = downloading ? Visibility.Visible : Visibility.Collapsed;
        CancelDownloadButton.IsEnabled = downloading;
        InstallUpdateButton.Visibility = available && u.ReadyToInstall && u.CanInstall
            ? Visibility.Visible : Visibility.Collapsed;
        InstallUpdateButton.IsEnabled = InstallUpdateButton.Visibility == Visibility.Visible;

        DownloadProgress.Visibility = downloading ? Visibility.Visible : Visibility.Collapsed;
        DownloadProgress.IsIndeterminate = u.DownloadStatus == "preparing" || u.DownloadTotalBytes <= 0;
        DownloadProgress.Value = u.DownloadTotalBytes > 0
            ? Math.Clamp((double)u.DownloadedBytes * 100.0 / u.DownloadTotalBytes, 0, 100) : 0;

        bool hasResult = downloading || installing || u.DownloadStatus is "ready" or "failed" or "cancelled"
            || u.LastCheckResult is not ("never_checked" or "unavailable");
        UpdateStatusText.Visibility = hasResult ? Visibility.Visible : Visibility.Collapsed;
        UpdateStatusText.Text = u.LastCheckResult == "checking" ? Loc.T("about.update_checking") :
            latest && !downloading && !installing ? Loc.T("about.update_latest") :
            u.DownloadStatus switch
        {
            "preparing" => Loc.T("about.update_preparing"),
            "downloading" => Loc.F("about.update_downloading_fmt", $"{DownloadProgress.Value:0}"),
            "ready" when !available => Loc.T("about.update_latest"),
            "ready" => u.CanInstall ? Loc.T("about.update_ready_install") : Loc.T("about.update_ready"),
            "cancelled" => Loc.T("about.update_cancelled"),
            "failed" => Loc.T("about.update_download_failed"),
            "installing" => Loc.T("about.update_installing"),
            _ => u.LastCheckResult switch
            {
                "checking" => Loc.T("about.update_checking"),
                "no_update" or "current_newer_than_latest" => Loc.T("about.update_latest"),
                "update_available" => Loc.F("about.update_available_fmt", u.LatestVersion ?? ""),
                "check_failed" => Loc.T("about.update_check_failed"),
                _ => ""
            }
        };
    }

    private async void AutoDownloadToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (_initializing || AutoDownloadToggle is null) return;
        var window = MainWindow.CurrentWindow;
        if (window is not null)
            await window.RunCommandAsync("set_auto_download_updates",
                new { enabled = AutoDownloadToggle.IsOn });
    }

    private async void CheckUpdate_Click(object sender, RoutedEventArgs e)
    {
        var window = MainWindow.CurrentWindow;
        if (window is null) return;
        CheckUpdateButton.IsEnabled = false;
        UpdateStatusText.Text = Loc.T("about.update_checking");
        try
        {
            if (!await window.RunCommandAsync("check_updates")) return;
            // The Python owner starts a worker; continue polling without blocking the UI.
            for (int i = 0; i < 30; i++)
            {
                if (_state.Update.LastCheckResult != "checking") break;
                await Task.Delay(650);
                if (!await window.ReloadAsync()) return;
            }
            if (_state.Update.LastCheckResult == "checking")
                UpdateStatusText.Text = Loc.T("about.update_still_checking");
        }
        finally
        {
            if (_state.Update.LastCheckResult != "checking")
                CheckUpdateButton.IsEnabled = true;
        }
    }

    private async void DownloadUpdate_Click(object sender, RoutedEventArgs e)
    {
        var window = MainWindow.CurrentWindow;
        if (window is null || !await window.RunCommandAsync("download_update")) return;
        for (int i = 0; i < 600; i++)
        {
            if (_state.Update.DownloadStatus is not ("preparing" or "downloading")) break;
            await Task.Delay(500);
            if (!await window.ReloadAsync()) break;
        }
    }

    private async void CancelDownload_Click(object sender, RoutedEventArgs e)
    {
        var window = MainWindow.CurrentWindow;
        if (window is not null) await window.RunCommandAsync("cancel_update_download");
    }

    private async void InstallUpdate_Click(object sender, RoutedEventArgs e)
    {
        if (!_state.Update.ReadyToInstall || !_state.Update.CanInstall) return;
        var confirm = new ContentDialog
        {
            XamlRoot = XamlRoot,
            Title = Loc.T("about.install_confirm_title"),
            Content = Loc.T("about.install_confirm_content"),
            PrimaryButtonText = Loc.T("about.install_update_btn"),
            CloseButtonText = Loc.T("about.install_confirm_later"),
            DefaultButton = ContentDialogButton.Close
        };
        if (await confirm.ShowAsync() != ContentDialogResult.Primary) return;
        var window = MainWindow.CurrentWindow;
        if (window is not null) await window.RunCommandAsync("install_update");
    }


    private async void GenerateDiagnostics_Click(object sender, RoutedEventArgs e)
    {
        GenerateDiagnosticsButton.IsEnabled = false;
        DiagnosticFeedback.Visibility = Visibility.Visible;
        DiagnosticFeedback.Text = Loc.T("about.diag_generating");
        try
        {
            var snapshot = await CoreClient.Current.ExecuteAsync("generate_diagnostic_bundle");
            var path = snapshot.DiagnosticBundlePath;
            if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
                throw new InvalidOperationException("diagnostic_bundle_missing");

            DiagnosticFeedback.Text = Loc.T("about.diag_opening");
            Process.Start(new ProcessStartInfo
            {
                FileName = "explorer.exe",
                Arguments = $"/select,\"{path}\"",
                UseShellExecute = true
            });
            DiagnosticFeedback.Text = Loc.F("about.diag_created_fmt", Path.GetFileName(path));
        }
        catch (Exception)
        {
            DiagnosticFeedback.Text = Loc.T("about.diag_failed");
        }
        finally
        {
            GenerateDiagnosticsButton.IsEnabled = true;
        }
    }

    private async void CopyDiagnostics_Click(object sender, RoutedEventArgs e)
    {
        CopyDiagnosticsButton.IsEnabled = false;
        DiagnosticFeedback.Visibility = Visibility.Visible;
        DiagnosticFeedback.Text = Loc.T("about.diag_collecting");
        try
        {
            var snapshot = await CoreClient.Current.ExecuteAsync("get_diagnostics");
            if (string.IsNullOrWhiteSpace(snapshot.DiagnosticText))
                throw new InvalidOperationException("diagnostic_text_missing");
            var data = new DataPackage { RequestedOperation = DataPackageOperation.Copy };
            data.SetText(snapshot.DiagnosticText);
            Clipboard.SetContent(data);
            try { Clipboard.Flush(); } catch (Exception) { /* clipboard content is already set */ }
            DiagnosticFeedback.Text = Loc.T("about.diag_copied");
        }
        catch (Exception)
        {
            DiagnosticFeedback.Text = Loc.T("about.diag_copy_failed");
        }
        finally
        {
            CopyDiagnosticsButton.IsEnabled = true;
        }
    }
}
