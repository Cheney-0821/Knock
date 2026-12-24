using System;
using System.IO;
using System.Threading.Tasks;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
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
            if (MainFrame.Content is IBackendRefreshable current) current.RefreshFromState();
            BackendStatus.IsOpen = false;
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
}
