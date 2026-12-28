using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Ellipse = Microsoft.UI.Xaml.Shapes.Ellipse;
using Microsoft.UI.Dispatching;
using Knock.UI.State;
using Knock.UI.Services;
using Windows.ApplicationModel.DataTransfer;

namespace Knock.UI.Pages;

public sealed partial class AboutPage : Page, IBackendRefreshable
{
    private readonly PrototypeState _state = PrototypeState.Current;
    private readonly DiagnosticFeedbackUploader _feedbackUploader = new();
    private bool _initializing = true;
    private readonly DispatcherQueueTimer _updateRefreshTimer;
    private bool _polling;
    private string _feedbackRenderKey = string.Empty;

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

    private void OpenExternalLink_Click(object sender, RoutedEventArgs e)
    {
        if (sender is FrameworkElement fe && fe.Tag is string url && url.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
        {
            try
            {
                Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
            }
            catch (Exception)
            {
                // Ignore shell launch errors if no default browser is registered.
            }
        }
    }

    private async void ThemeCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_initializing || ThemeCombo is null || ThemeCombo.SelectedIndex < 0) return;
        _state.ThemeSelection = ThemeCombo.SelectedIndex;
        string bannerStyle = ThemeCombo.SelectedIndex switch
        {
            1 => "light",
            2 => "dark",
            _ => "auto"
        };
        ElementTheme theme = ThemeCombo.SelectedIndex switch
        {
            1 => ElementTheme.Light,
            2 => ElementTheme.Dark,
            _ => ElementTheme.Default
        };
        MainWindow.CurrentWindow?.SetAppTheme(theme);
        if (MainWindow.CurrentWindow is not null)
        {
            await MainWindow.CurrentWindow.RunCommandAsync("patch_settings", new
            {
                values = new System.Collections.Generic.Dictionary<string, object>
                {
                    ["banner_style"] = bannerStyle
                }
            });
        }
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
        AppSummaryText.Text = Loc.T("about.summary");
        GitHubLinkButton.Content = Loc.T("about.link_github");
        WebsiteLinkButton.Content = Loc.T("about.link_website");
        ChangelogLinkButton.Content = Loc.T("about.changelog_btn");
        VersionSectionHeader.Text = Loc.T("about.version_section");
        AutoDownloadTitleText.Text = Loc.T("about.auto_download_header");
        AutoDownloadDescText.Text = Loc.T("about.auto_download_desc");
        CheckUpdateButton.Content = Loc.T("about.check_update_btn");
        DownloadUpdateButton.Content = Loc.T("about.download_update_btn");
        CancelDownloadButton.Content = Loc.T("about.cancel_download_btn");
        InstallUpdateButton.Content = Loc.T("about.install_update_btn");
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
        DiagSectionHeader.Text = Loc.T("about.diag_section");
        LocalDiagHeaderText.Text = Loc.T("about.local_diag_header");
        LocalDiagDescText.Text = Loc.T("about.local_diag_desc");
        CopyDiagnosticsButton.Content = Loc.T("about.copy_diag_header");
        GenerateDiagnosticsButton.Content = Loc.T("about.gen_diag_header");
        FeedbackCard.Header = Loc.T("about.feedback_header");
        FeedbackCard.Description = Loc.T("about.feedback_desc");
        FeedbackButton.Content = Loc.T("about.feedback_btn");
        MyFeedbackHeaderText.Text = Loc.T("about.my_feedback_header");
    }

    private async void OpenChangelog_Click(object sender, RoutedEventArgs e)
    {
        if (MainWindow.CurrentWindow is not null)
        {
            await MainWindow.CurrentWindow.ShowChangelogDialogAsync();
        }
    }

    private async void RefreshFeedback_Click(object sender, RoutedEventArgs e)
    {
        var window = MainWindow.CurrentWindow;
        if (window is null) return;
        RefreshFeedbackButton.IsEnabled = false;
        RefreshFeedbackButton.Content = Loc.T("about.my_feedback_refreshing");
        await window.RunCommandAsync("refresh_feedback_status");
    }

    private static Brush? TryGetBrush(string key) =>
        Application.Current.Resources.TryGetValue(key, out var val) && val is Brush b ? b : null;

    private void RefreshMyFeedbackSection()
    {
        var items = _state.FeedbackHistory;
        if (items.Count == 0)
        {
            MyFeedbackExpander.Visibility = Visibility.Collapsed;
            _feedbackRenderKey = string.Empty;
            return;
        }
        MyFeedbackExpander.Visibility = Visibility.Visible;
        MyFeedbackDescText.Text = Loc.F("about.my_feedback_desc_fmt", items.Count.ToString());
        RefreshFeedbackButton.IsEnabled = !_state.FeedbackRefreshing;
        RefreshFeedbackButton.Content = _state.FeedbackRefreshing
            ? Loc.T("about.my_feedback_refreshing")
            : Loc.T("about.my_feedback_refresh");

        var keyBuilder = new StringBuilder(_state.ResolvedLanguage);
        foreach (var it in items)
        {
            keyBuilder.Append('|').Append(it.FeedbackId).Append(':').Append(it.Status)
                .Append(':').Append(it.FixedInVersion ?? "").Append(':').Append(it.Reply ?? "");
        }
        string renderKey = keyBuilder.ToString();
        if (renderKey == _feedbackRenderKey) return;
        _feedbackRenderKey = renderKey;

        MyFeedbackListPanel.Children.Clear();
        foreach (var item in items)
        {
            var cardStack = new StackPanel { Spacing = 6 };

            var topRow = new Grid { ColumnSpacing = 10 };
            topRow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            topRow.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

            string shortId = item.FeedbackId.Length >= 8 ? item.FeedbackId[..8] : item.FeedbackId;
            var metaText = new TextBlock
            {
                Text = Loc.F("about.my_feedback_meta_fmt", shortId, string.IsNullOrWhiteSpace(item.Version) ? "-" : item.Version),
                FontSize = 12,
                Foreground = TryGetBrush("TextFillColorSecondaryBrush"),
                VerticalAlignment = VerticalAlignment.Center,
            };
            Grid.SetColumn(metaText, 0);
            topRow.Children.Add(metaText);

            string statusKey = item.Status switch
            {
                "fixed" => "about.my_feedback_status_fixed",
                "fixing" or "investigating" => "about.my_feedback_status_fixing",
                "accepted" or "replied" => "about.my_feedback_status_accepted",
                "declined" => "about.my_feedback_status_declined",
                _ => "about.my_feedback_status_unreplied",
            };
            string dotBrushKey = item.Status switch
            {
                "fixed" => "SystemFillColorSuccessBrush",
                "fixing" or "investigating" => "SystemFillColorCautionBrush",
                "accepted" or "replied" => "AccentFillColorDefaultBrush",
                _ => "TextFillColorTertiaryBrush",
            };
            var statusRow = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 6,
                VerticalAlignment = VerticalAlignment.Center,
            };
            statusRow.Children.Add(new Ellipse
            {
                Width = 6,
                Height = 6,
                VerticalAlignment = VerticalAlignment.Center,
                Fill = TryGetBrush(dotBrushKey),
            });
            statusRow.Children.Add(new TextBlock
            {
                Text = Loc.T(statusKey),
                FontSize = 12,
                Foreground = TryGetBrush("TextFillColorSecondaryBrush"),
                VerticalAlignment = VerticalAlignment.Center,
            });
            Grid.SetColumn(statusRow, 1);
            topRow.Children.Add(statusRow);
            cardStack.Children.Add(topRow);

            cardStack.Children.Add(new TextBlock
            {
                Text = string.IsNullOrWhiteSpace(item.Summary)
                    ? Loc.T("about.my_feedback_no_summary")
                    : item.Summary,
                FontSize = 13,
                TextWrapping = TextWrapping.Wrap,
                Foreground = string.IsNullOrWhiteSpace(item.Summary)
                    ? TryGetBrush("TextFillColorTertiaryBrush")
                    : TryGetBrush("TextFillColorPrimaryBrush"),
            });

            if (!string.IsNullOrWhiteSpace(item.Reply))
            {
                var replyStack = new StackPanel { Spacing = 2 };
                replyStack.Children.Add(new TextBlock
                {
                    Text = Loc.T("about.my_feedback_reply_label"),
                    FontSize = 11,
                    Foreground = TryGetBrush("TextFillColorTertiaryBrush"),
                });
                replyStack.Children.Add(new TextBlock
                {
                    Text = item.Reply,
                    FontSize = 12.5,
                    TextWrapping = TextWrapping.Wrap,
                    Foreground = TryGetBrush("TextFillColorSecondaryBrush"),
                });
                cardStack.Children.Add(new Border
                {
                    BorderThickness = new Thickness(2, 0, 0, 0),
                    BorderBrush = TryGetBrush("ControlStrongStrokeColorDefaultBrush"),
                    Padding = new Thickness(10, 2, 0, 2),
                    Margin = new Thickness(0, 2, 0, 0),
                    Child = replyStack,
                });
            }

            MyFeedbackListPanel.Children.Add(new Border
            {
                CornerRadius = new CornerRadius(6),
                Padding = new Thickness(14, 11, 14, 11),
                BorderThickness = new Thickness(1),
                BorderBrush = TryGetBrush("CardStrokeColorDefaultBrush"),
                Background = TryGetBrush("CardBackgroundFillColorDefaultBrush"),
                Child = cardStack,
            });
        }
    }

    public void RefreshFromState()
    {
        var u = _state.Update;
        var current = string.IsNullOrWhiteSpace(u.CurrentVersion) ? Loc.T("common.unknown") : u.CurrentVersion;
        _initializing = true;
        ApplyLocalization();
        VersionHeaderText.Text = Loc.F("about.version_header_fmt", current);
        var themeIdx = _state.ThemeSelection;
        ThemeCombo.SelectedIndex = -1;
        ThemeCombo.SelectedIndex = themeIdx;
        var langIdx = LanguageIndex(_state.LanguagePreference);
        LanguageCombo.SelectedIndex = -1;
        LanguageCombo.SelectedIndex = langIdx;
        AutoDownloadCheckBox.IsChecked = u.AutoDownloadUpdates;
        _initializing = false;

        bool downloading = u.DownloadStatus is "preparing" or "downloading";
        bool installing = u.DownloadStatus == "installing";
        bool available = u.LastCheckResult == "update_available";
        bool latest = u.LastCheckResult is "no_update" or "current_newer_than_latest";
        bool readyToInstall = available && !downloading && !installing && u.ReadyToInstall && u.CanInstall;
        bool canDownload = available && !downloading && !installing && !u.ReadyToInstall;
        bool showCheck = !installing && !downloading && !readyToInstall && !canDownload;

        // Single morphing primary action in the Expander header (mutually exclusive).
        CheckUpdateButton.Visibility = showCheck ? Visibility.Visible : Visibility.Collapsed;
        CheckUpdateButton.IsEnabled = showCheck && u.LastCheckResult != "checking";
        DownloadUpdateButton.Visibility = canDownload ? Visibility.Visible : Visibility.Collapsed;
        DownloadUpdateButton.IsEnabled = canDownload;
        CancelDownloadButton.Visibility = !installing && downloading ? Visibility.Visible : Visibility.Collapsed;
        CancelDownloadButton.IsEnabled = !installing && downloading;
        InstallUpdateButton.Visibility = readyToInstall ? Visibility.Visible : Visibility.Collapsed;
        InstallUpdateButton.IsEnabled = readyToInstall;

        DownloadProgress.Visibility = downloading ? Visibility.Visible : Visibility.Collapsed;
        DownloadProgress.IsIndeterminate = u.DownloadStatus == "preparing" || u.DownloadTotalBytes <= 0;
        DownloadProgress.Value = u.DownloadTotalBytes > 0
            ? Math.Clamp((double)u.DownloadedBytes * 100.0 / u.DownloadTotalBytes, 0, 100) : 0;

        string statusText = u.LastCheckResult == "checking" ? Loc.T("about.update_checking") :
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
                _ => Loc.T("about.check_update_desc")
            }
        };
        UpdateStatusText.Text = string.IsNullOrWhiteSpace(statusText) ? Loc.T("about.check_update_desc") : statusText;
        RefreshMyFeedbackSection();
    }

    private async void AutoDownloadCheckBox_Changed(object sender, RoutedEventArgs e)
    {
        if (_initializing || AutoDownloadCheckBox is null) return;
        var window = MainWindow.CurrentWindow;
        if (window is not null)
            await window.RunCommandAsync("set_auto_download_updates",
                new { enabled = AutoDownloadCheckBox.IsChecked == true });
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
            PrimaryButtonStyle = (Style)Application.Current.Resources["AccentButtonStyle"],
            CloseButtonText = Loc.T("about.install_confirm_later"),
            DefaultButton = ContentDialogButton.Primary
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

    private async void OpenFeedbackDialog_Click(object sender, RoutedEventArgs e)
    {
        string? bundlePath = null;
        Guid requestId = Guid.NewGuid();
        bool busy = false;
        bool submitted = false;
        CancellationTokenSource? uploadCts = null;

        var bundleTitle = new TextBlock
        {
            Text = Loc.T("about.feedback_bundle_label"),
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
        };
        var bundleStatus = new TextBlock
        {
            Text = Loc.T("about.feedback_bundle_none"),
            FontSize = 12,
            TextWrapping = TextWrapping.Wrap,
            Foreground = (Microsoft.UI.Xaml.Media.Brush)Application.Current.Resources["TextFillColorSecondaryBrush"],
        };
        var inspectLink = new HyperlinkButton
        {
            Content = Loc.T("about.feedback_open_folder"),
            Padding = new Thickness(0, 2, 0, 2),
            Visibility = Visibility.Collapsed,
        };
        inspectLink.Click += (_, _) =>
        {
            if (!string.IsNullOrWhiteSpace(bundlePath) && File.Exists(bundlePath))
            {
                try
                {
                    Process.Start(new ProcessStartInfo
                    {
                        FileName = "explorer.exe",
                        Arguments = $"/select,\"{bundlePath}\"",
                        UseShellExecute = true,
                    });
                }
                catch (Exception) { }
            }
        };

        var bundleInfoPanel = new StackPanel { Spacing = 2 };
        bundleInfoPanel.Children.Add(bundleTitle);
        bundleInfoPanel.Children.Add(bundleStatus);
        bundleInfoPanel.Children.Add(inspectLink);

        var accentStyle = (Style)Application.Current.Resources["AccentButtonStyle"];

        var genBundleBtn = new Button
        {
            Content = Loc.T("about.gen_diag_header"),
            Style = accentStyle,
            VerticalAlignment = VerticalAlignment.Top,
        };

        var bundleHeaderGrid = new Grid { ColumnSpacing = 12 };
        bundleHeaderGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        bundleHeaderGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        Grid.SetColumn(bundleInfoPanel, 0);
        Grid.SetColumn(genBundleBtn, 1);
        bundleHeaderGrid.Children.Add(bundleInfoPanel);
        bundleHeaderGrid.Children.Add(genBundleBtn);

        var descBox = new TextBox
        {
            PlaceholderText = Loc.T("about.feedback_desc_placeholder"),
            AcceptsReturn = true,
            TextWrapping = TextWrapping.Wrap,
            Height = 96,
            MaxLength = 300,
        };
        var emailBox = new TextBox
        {
            PlaceholderText = Loc.T("about.feedback_email_placeholder"),
            MaxLength = 254,
        };
        var consentBox = new CheckBox
        {
            Content = Loc.T("about.feedback_consent"),
        };
        var resultText = new TextBlock
        {
            FontSize = 12,
            TextWrapping = TextWrapping.Wrap,
            Foreground = (Microsoft.UI.Xaml.Media.Brush)Application.Current.Resources["TextFillColorSecondaryBrush"],
            Visibility = Visibility.Collapsed,
        };

        var content = new StackPanel { Spacing = 14, Width = 440 };
        content.Children.Add(bundleHeaderGrid);
        content.Children.Add(descBox);
        content.Children.Add(emailBox);
        content.Children.Add(consentBox);
        content.Children.Add(resultText);

        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot,
            Title = Loc.T("about.feedback_header"),
            Content = content,
            PrimaryButtonText = Loc.T("about.feedback_submit"),
            PrimaryButtonStyle = accentStyle,
            CloseButtonText = Loc.T("about.feedback_close"),
            DefaultButton = ContentDialogButton.Primary,
            IsPrimaryButtonEnabled = false,
        };

        void RefreshSubmitEnabled()
        {
            bool hasFile = !string.IsNullOrWhiteSpace(bundlePath) && File.Exists(bundlePath);
            dialog.IsPrimaryButtonEnabled = !busy && !submitted && hasFile && consentBox.IsChecked == true;
            genBundleBtn.IsEnabled = !busy && !submitted;
            descBox.IsEnabled = !busy && !submitted;
            emailBox.IsEnabled = !busy && !submitted;
            consentBox.IsEnabled = !busy && !submitted;
        }

        consentBox.Checked += (_, _) => RefreshSubmitEnabled();
        consentBox.Unchecked += (_, _) => RefreshSubmitEnabled();

        genBundleBtn.Click += async (_, _) =>
        {
            busy = true;
            submitted = false;
            resultText.Visibility = Visibility.Collapsed;
            bundleStatus.Text = Loc.T("about.diag_generating");
            inspectLink.Visibility = Visibility.Collapsed;
            RefreshSubmitEnabled();
            try
            {
                var snapshot = await CoreClient.Current.ExecuteAsync("generate_diagnostic_bundle");
                var path = snapshot.DiagnosticBundlePath;
                if (string.IsNullOrWhiteSpace(path) || !File.Exists(path))
                    throw new InvalidOperationException("diagnostic_bundle_missing");

                bundlePath = path;
                requestId = Guid.NewGuid();
                long kb = Math.Max(1, new FileInfo(path).Length / 1024);
                bundleStatus.Text = Loc.F("about.feedback_bundle_ready_fmt", Path.GetFileName(path), kb.ToString());
                inspectLink.Visibility = Visibility.Visible;
            }
            catch (Exception)
            {
                bundlePath = null;
                bundleStatus.Text = Loc.T("about.diag_failed");
            }
            finally
            {
                busy = false;
                RefreshSubmitEnabled();
            }
        };

        dialog.PrimaryButtonClick += async (d, args) =>
        {
            args.Cancel = true; // Keep dialog open to show progress & receipt.
            if (busy || submitted || string.IsNullOrWhiteSpace(bundlePath)) return;

            string email = emailBox.Text?.Trim() ?? string.Empty;
            if (!DiagnosticFeedbackUploader.IsValidOptionalEmail(email))
            {
                resultText.Text = Loc.T("about.feedback_err_email");
                resultText.Visibility = Visibility.Visible;
                return;
            }

            busy = true;
            resultText.Text = Loc.T("about.feedback_uploading");
            resultText.Visibility = Visibility.Visible;
            RefreshSubmitEnabled();
            uploadCts = new CancellationTokenSource();

            try
            {
                string version = string.IsNullOrWhiteSpace(_state.Update.CurrentVersion)
                    ? "1.8.0"
                    : _state.Update.CurrentVersion;
                var res = await _feedbackUploader.UploadAsync(
                    bundlePath,
                    version,
                    email,
                    descBox.Text,
                    requestId,
                    uploadCts.Token);

                if (res.Success)
                {
                    submitted = true;
                    string fid = res.FeedbackId ?? requestId.ToString("D");
                    resultText.Text = Loc.F("about.feedback_success_fmt", fid);
                    if (MainWindow.CurrentWindow is not null)
                    {
                        try
                        {
                            await MainWindow.CurrentWindow.RunCommandAsync("record_feedback_submission", new
                            {
                                feedback_id = fid,
                                version,
                                summary = descBox.Text?.Trim() ?? string.Empty,
                            });
                        }
                        catch (Exception)
                        {
                            // Local receipt persistence is best-effort and never invalidates a submitted upload.
                        }
                    }
                }
                else
                {
                    resultText.Text = res.ResultCode switch
                    {
                        "RateLimited" => Loc.F("about.feedback_err_rate_limit_fmt", res.RetryAfterSeconds.ToString()),
                        "EmailInvalid" => Loc.T("about.feedback_err_email"),
                        "DescriptionInvalid" => Loc.T("about.feedback_err_desc"),
                        "ArchiveTooLarge" => Loc.T("about.feedback_err_too_large"),
                        "NetworkUnavailable" or "Timeout" => Loc.T("about.feedback_err_network"),
                        "RequestIdConflict" => Loc.T("about.feedback_err_conflict"),
                        _ => Loc.T("about.feedback_err_generic"),
                    };
                }
            }
            finally
            {
                uploadCts?.Dispose();
                uploadCts = null;
                busy = false;
                RefreshSubmitEnabled();
            }
        };

        dialog.Closing += (_, _) => uploadCts?.Cancel();
        await dialog.ShowAsync();
    }
}
