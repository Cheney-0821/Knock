using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Ellipse = Microsoft.UI.Xaml.Shapes.Ellipse;
using Microsoft.UI.Windowing;
using Knock.UI.Pages;
using Knock.UI.Services;
using Knock.UI.State;
using Windows.Graphics;
using System.Runtime.InteropServices;

namespace Knock.UI;

public interface IBackendRefreshable { void RefreshFromState(); }

public sealed partial class MainWindow : Window
{
    public static MainWindow? CurrentWindow { get; private set; }
    private bool _whatsNewDialogOpen;
    private string? _whatsNewHandledVersion;
    private string? _activeNoticeId;
    public void SetAppTheme(ElementTheme theme) => Root.RequestedTheme = theme;
    public void ApplyThemeFromState()
    {
        ElementTheme theme = PrototypeState.Current.ThemeSelection switch
        {
            1 => ElementTheme.Light,
            2 => ElementTheme.Dark,
            _ => ElementTheme.Default
        };
        SetAppTheme(theme);
    }
    [DllImport("user32.dll")] private static extern uint GetDpiForWindow(nint hwnd);

    public MainWindow()
    {
        InitializeComponent();
        CurrentWindow = this;
        ExtendsContentIntoTitleBar = true;
        SetTitleBar(DragTitleBar);
        var hwnd = WinRT.Interop.WindowNative.GetWindowHandle(this);
        // Same original app.ico as Python tray and installer; sets taskbar/Alt+Tab icon.
        var iconPath = Path.Combine(AppContext.BaseDirectory, "Assets", "app.ico");
        if (File.Exists(iconPath)) AppWindow.SetIcon(iconPath);
        double scale = Math.Max(1.0, GetDpiForWindow(hwnd) / 96.0);
        var work = DisplayArea.Primary.WorkArea;
        int targetW = Math.Min((int)Math.Round(920 * scale), Math.Max(640, work.Width - 40));
        int targetH = Math.Min((int)Math.Round(650 * scale), Math.Max(480, work.Height - 40));
        AppWindow.Resize(new SizeInt32(targetW, targetH));
        CenterNewWindowOnPrimaryDisplay();
        MainNav.SelectedItem = OverviewNav;
        ApplyLocalization();
        if (MainFrame.Content is null) MainFrame.Navigate(typeof(OverviewPage));
        Root.Loaded += (_, _) => _ = ReloadAsync();
    }

    public void ApplyLocalization()
    {
        OverviewNav.Content = Loc.T("nav.overview");
        AppearanceNav.Content = Loc.T("nav.appearance");
        QuietNav.Content = Loc.T("nav.quiet");
        AboutNav.Content = Loc.T("nav.about");
        BackendStatus.Title = Loc.T("banner.backend_error_title");
    }

    private void CenterNewWindowOnPrimaryDisplay()
    {
        // Apply only when a new WinUI window is created. Do not reposition a
        // window whenever it merely receives focus (Alt+Tab, another app, etc.).
        var display = DisplayArea.Primary;
        var work = display.WorkArea;
        var bounds = display.OuterBounds;
        var size = AppWindow.Size;
        int x = bounds.X + work.X + Math.Max(0, (work.Width - size.Width) / 2);
        int y = bounds.Y + work.Y + Math.Max(0, (work.Height - size.Height) / 2);
        AppWindow.Move(new PointInt32(x, y));
    }

    public async Task<bool> ReloadAsync()
    {
        return await RunCommandAsync("get_state");
    }

    public async Task<bool> RunCommandAsync(string action, object? arguments = null)
    {
        try
        {
            var snapshot = await CoreClient.Current.ExecuteAsync(action, arguments);
            PrototypeState.Current.Apply(snapshot);
            ApplyThemeFromState();
            ApplyLocalization();
            ApplyNoticeFromState();
            if (MainFrame.Content is IBackendRefreshable current) current.RefreshFromState();
            BackendStatus.IsOpen = false;
            _ = TryShowWhatsNewAsync();
            return true;
        }
        catch (Exception ex)
        {
            BackendStatus.Message = ex.Message;
            BackendStatus.IsOpen = true;
            return false;
        }
    }

    private void MainNav_SelectionChanged(NavigationView sender, NavigationViewSelectionChangedEventArgs args)
    {
        var tag = args.SelectedItemContainer?.Tag?.ToString();
        Type page = tag switch
        {
            "overview" => typeof(OverviewPage),
            "appearance" => typeof(AppearancePage),
            "quiet" => typeof(QuietPage),
            "about" => typeof(AboutPage),
            _ => typeof(OverviewPage)
        };
        if (MainFrame.CurrentSourcePageType != page) MainFrame.Navigate(page);
        if (MainFrame.Content is IBackendRefreshable refresh) refresh.RefreshFromState();
    }

    private void ApplyNoticeFromState()
    {
        var notice = PrototypeState.Current.ActiveNotice;
        if (notice is null || string.IsNullOrWhiteSpace(notice.Id) || string.IsNullOrWhiteSpace(notice.Title))
        {
            _activeNoticeId = null;
            NoticeBanner.ActionButton = null;
            NoticeBanner.IsOpen = false;
            return;
        }
        _activeNoticeId = notice.Id;
        NoticeBanner.Title = notice.Title;
        NoticeBanner.Message = notice.Body ?? string.Empty;
        NoticeBanner.Severity = string.Equals(notice.Level, "warning", StringComparison.OrdinalIgnoreCase)
            ? InfoBarSeverity.Warning
            : InfoBarSeverity.Informational;
        if (!string.IsNullOrWhiteSpace(notice.Url) &&
            notice.Url.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
        {
            var url = notice.Url;
            var link = new HyperlinkButton
            {
                Content = Loc.T("notice.learn_more"),
                Padding = new Thickness(4, 2, 4, 2),
            };
            link.Click += (_, _) =>
            {
                try { Process.Start(new ProcessStartInfo(url) { UseShellExecute = true }); }
                catch (Exception) { }
            };
            NoticeBanner.ActionButton = link;
        }
        else
        {
            NoticeBanner.ActionButton = null;
        }
        NoticeBanner.IsOpen = true;
    }

    private async void NoticeBanner_Closed(InfoBar sender, InfoBarClosedEventArgs args)
    {
        if (args.Reason != InfoBarCloseReason.CloseButton) return;
        var nid = _activeNoticeId;
        _activeNoticeId = null;
        if (!string.IsNullOrWhiteSpace(nid))
        {
            await RunCommandAsync("dismiss_notice", new { notice_id = nid });
        }
    }

    private async Task TryShowWhatsNewAsync()
    {
        var wn = PrototypeState.Current.WhatsNew;
        if (wn is null || string.IsNullOrWhiteSpace(wn.Version)) return;
        if (_whatsNewDialogOpen || _whatsNewHandledVersion == wn.Version) return;
        if (Root.XamlRoot is null) return;

        _whatsNewDialogOpen = true;
        _whatsNewHandledVersion = wn.Version;
        var resolvedIds = wn.ResolvedFeedback
            .Where(x => !string.IsNullOrWhiteSpace(x.FeedbackId))
            .Select(x => x.FeedbackId)
            .ToList();

        try
        {
            var body = new StackPanel { Spacing = 14 };
            if (wn.ResolvedFeedback.Count > 0)
            {
                var resolvedStack = new StackPanel { Spacing = 4 };
                var headerRow = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
                headerRow.Children.Add(new Ellipse
                {
                    Width = 6,
                    Height = 6,
                    VerticalAlignment = VerticalAlignment.Center,
                    Fill = TryGetBrush("SystemFillColorSuccessBrush"),
                });
                headerRow.Children.Add(new TextBlock
                {
                    Text = Loc.T("whatsnew.resolved_title"),
                    FontSize = 13,
                    FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                    TextWrapping = TextWrapping.Wrap,
                });
                resolvedStack.Children.Add(headerRow);
                foreach (var fb in wn.ResolvedFeedback)
                {
                    if (!string.IsNullOrWhiteSpace(fb.Reply))
                    {
                        resolvedStack.Children.Add(new TextBlock
                        {
                            Text = fb.Reply,
                            FontSize = 12.5,
                            TextWrapping = TextWrapping.Wrap,
                            Foreground = TryGetBrush("TextFillColorSecondaryBrush"),
                            Margin = new Thickness(14, 0, 0, 0),
                        });
                    }
                }
                body.Children.Add(new Border
                {
                    CornerRadius = new CornerRadius(6),
                    Padding = new Thickness(12, 10, 12, 10),
                    BorderThickness = new Thickness(1),
                    BorderBrush = TryGetBrush("CardStrokeColorDefaultBrush"),
                    Background = TryGetBrush("CardBackgroundFillColorSecondaryBrush"),
                    Child = resolvedStack,
                });
            }

            if (wn.Sections.Count > 0)
            {
                AppendChangelogSections(body, wn.Sections);
            }
            else
            {
                body.Children.Add(new TextBlock
                {
                    Text = Loc.T("whatsnew.empty_body"),
                    TextWrapping = TextWrapping.Wrap,
                });
            }

            var scroll = new ScrollViewer
            {
                MaxHeight = 360,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                Content = body,
            };

            var dialog = new ContentDialog
            {
                XamlRoot = Root.XamlRoot,
                Title = Loc.F("whatsnew.title_fmt", wn.Version),
                Content = scroll,
                PrimaryButtonText = Loc.T("whatsnew.ok"),
                DefaultButton = ContentDialogButton.Primary,
            };
            dialog.Opened += CompactDialogFooter;
            await dialog.ShowAsync();
        }
        catch (Exception)
        {
            // Ignore if another dialog is already open or window is closing.
        }
        finally
        {
            _whatsNewDialogOpen = false;
            await RunCommandAsync("acknowledge_whats_new", new { feedback_ids = resolvedIds });
        }
    }

    public async Task ShowChangelogDialogAsync()
    {
        if (Root.XamlRoot is null) return;
        List<CoreChangelogEntry> entries;
        try
        {
            var snap = await CoreClient.Current.ExecuteAsync("get_changelog");
            entries = snap.Changelog ?? new List<CoreChangelogEntry>();
        }
        catch (Exception)
        {
            entries = new List<CoreChangelogEntry>();
        }

        var panel = new StackPanel { Spacing = 18 };
        if (entries.Count == 0)
        {
            panel.Children.Add(new TextBlock
            {
                Text = Loc.T("about.changelog_empty"),
                Opacity = 0.75,
                TextWrapping = TextWrapping.Wrap,
            });
        }
        else
        {
            for (int i = 0; i < entries.Count; i++)
            {
                var entry = entries[i];
                var block = new StackPanel { Spacing = 8 };
                string headerText = string.IsNullOrWhiteSpace(entry.Date)
                    ? $"v{entry.Version}"
                    : $"v{entry.Version}  ·  {entry.Date}";
                block.Children.Add(new TextBlock
                {
                    Text = headerText,
                    FontSize = 15,
                    FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                });
                AppendChangelogSections(block, entry.Sections);
                panel.Children.Add(block);
                if (i < entries.Count - 1)
                {
                    panel.Children.Add(new Border
                    {
                        Height = 1,
                        Opacity = 0.15,
                        Background = TryGetBrush("TextFillColorPrimaryBrush"),
                    });
                }
            }
        }

        var dialog = new ContentDialog
        {
            XamlRoot = Root.XamlRoot,
            Title = Loc.T("about.changelog_title"),
            Content = new ScrollViewer
            {
                MaxHeight = 420,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                Content = panel,
            },
            CloseButtonText = Loc.T("about.changelog_close"),
            DefaultButton = ContentDialogButton.Close,
        };
        dialog.Opened += CompactDialogFooter;
        try
        {
            await dialog.ShowAsync();
        }
        catch (Exception)
        {
            // Ignore if another dialog is already active.
        }
    }

    private static void CompactDialogFooter(ContentDialog sender, ContentDialogOpenedEventArgs args)
    {
        var commandSpace = FindDescendant<Grid>(sender, "CommandSpace");
        if (commandSpace is null) return;
        commandSpace.Padding = new Thickness(24, 12, 24, 12);
        var visibleButtons = new List<Button>();
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(commandSpace); i++)
        {
            if (VisualTreeHelper.GetChild(commandSpace, i) is Button btn && btn.Visibility == Visibility.Visible)
                visibleButtons.Add(btn);
        }
        if (visibleButtons.Count == 1)
        {
            visibleButtons[0].HorizontalAlignment = HorizontalAlignment.Right;
            visibleButtons[0].MinWidth = 96;
        }
    }

    private static T? FindDescendant<T>(DependencyObject root, string name) where T : FrameworkElement
    {
        int count = VisualTreeHelper.GetChildrenCount(root);
        for (int i = 0; i < count; i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T fe && fe.Name == name) return fe;
            var nested = FindDescendant<T>(child, name);
            if (nested is not null) return nested;
        }
        return null;
    }

    private static Brush? TryGetBrush(string key) =>
        Application.Current.Resources.TryGetValue(key, out var val) && val is Brush b ? b : null;

    private static void AppendChangelogSections(StackPanel container, List<CoreChangelogSection> sections)
    {
        foreach (var sec in sections)
        {
            if (!string.IsNullOrWhiteSpace(sec.Heading))
            {
                container.Children.Add(new TextBlock
                {
                    Text = sec.Heading,
                    FontSize = 13,
                    FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                    Opacity = 0.82,
                    Margin = new Thickness(0, 2, 0, 0),
                });
            }
            var list = new StackPanel { Spacing = 6 };
            foreach (var item in sec.Items)
            {
                list.Children.Add(new TextBlock
                {
                    Text = "• " + item,
                    FontSize = 13,
                    TextWrapping = TextWrapping.Wrap,
                    LineHeight = 20,
                    Margin = new Thickness(2, 0, 0, 0),
                });
            }
            container.Children.Add(list);
        }
    }
}
