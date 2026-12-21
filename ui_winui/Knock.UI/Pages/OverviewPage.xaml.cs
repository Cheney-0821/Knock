using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Collections.Specialized;
using System.ComponentModel;
using System.Linq;
using System.Numerics;
using System.Threading.Tasks;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.UI.Dispatching;
using Knock.UI.Models;
using Knock.UI.Services;
using Knock.UI.State;
using Windows.ApplicationModel.DataTransfer;
using Windows.Storage;
using Windows.Storage.Pickers;
using Windows.UI;

namespace Knock.UI.Pages;

public sealed partial class OverviewPage : Page, IBackendRefreshable
{
    private static readonly string[] PresetAvatarColors =
    [
        "#0078D4", "#07C160", "#1677FF", "#FF6B00",
        "#E81123", "#881798", "#00B7C3", "#636366"
    ];

    private readonly PrototypeState _state = PrototypeState.Current;
    public ObservableCollection<MonitoredApp> Apps => _state.Apps;
    private bool _initializing = true;
    private readonly HashSet<MonitoredApp> _observedApps = new();
    private readonly DispatcherQueueTimer _statusTimer;
    private bool _polling;

    public OverviewPage()
    {
        InitializeComponent();
        _statusTimer = DispatcherQueue.CreateTimer();
        _statusTimer.Interval = TimeSpan.FromSeconds(6);
        _statusTimer.Tick += async (_, _) =>
        {
            if (_polling || MainWindow.CurrentWindow is null) return;
            _polling = true;
            try { await MainWindow.CurrentWindow.ReloadAsync(); }
            finally { _polling = false; }
        };
        RefreshFromState();
        Loaded += (_, _) =>
        {
            Apps.CollectionChanged += AppsChanged;
            SyncAppSubscriptions();
            UpdateAppSummary();
            _statusTimer.Start();
        };
        Unloaded += (_, _) =>
        {
            _statusTimer.Stop();
            Apps.CollectionChanged -= AppsChanged;
            foreach (var app in _observedApps) app.PropertyChanged -= AppChanged;
            _observedApps.Clear();
        };
    }

    public void RefreshFromState()
    {
        _initializing = true;
        ApplyLocalization();
        MonitorToggle.IsOn = _state.Monitoring;
        MonitorStatusText.Text = _state.Monitoring ? Loc.T("overview.status_on") : Loc.T("overview.status_paused");
        UpdateAppSummary();
        _initializing = false;
    }

    private void ApplyLocalization()
    {
        PageTitleText.Text = Loc.T("overview.title");
        MonitorCard.Header = Loc.T("overview.monitor_header");
        MonitorCard.Description = Loc.T("overview.monitor_desc");
        MonitorToggle.OnContent = Loc.T("common.on");
        MonitorToggle.OffContent = Loc.T("common.off");
        AddedAppsHeader.Text = Loc.T("overview.added_apps_header");
        AddAppButton.Content = Loc.T("overview.add_app");
        EmptyTitleText.Text = Loc.T("overview.empty_title");
        EmptySubtitleText.Text = Loc.T("overview.empty_subtitle");
        EmptyNoteText.Text = Loc.T("overview.empty_note");
        ContinueDropTitleText.Text = Loc.T("overview.continue_drop_title");
        ContinueDropSubtitleText.Text = Loc.T("overview.continue_drop_subtitle");
    }

    private void SyncAppSubscriptions()
    {
        var current = new HashSet<MonitoredApp>(Apps);
        foreach (var app in _observedApps)
            if (!current.Contains(app)) app.PropertyChanged -= AppChanged;
        foreach (var app in current)
            if (!_observedApps.Contains(app)) app.PropertyChanged += AppChanged;
        _observedApps.Clear();
        foreach (var app in current) _observedApps.Add(app);
    }

    private void AppsChanged(object? sender, NotifyCollectionChangedEventArgs args)
    {
        SyncAppSubscriptions();
        UpdateAppSummary();
    }

    private async void AppChanged(object? sender, PropertyChangedEventArgs args)
    {
        if (args.PropertyName != nameof(MonitoredApp.IsEnabled)) return;
        UpdateAppSummary();
        if (_state.IsHydrating || sender is not MonitoredApp app) return;
        await MainWindow.CurrentWindow!.RunCommandAsync("set_app_enabled",
            new { process_name = app.ProcessName, enabled = app.IsEnabled });
    }

    private void UpdateAppSummary()
    {
        if (CountSummaryText is not null)
            CountSummaryText.Text = Loc.F("overview.count_summary_fmt", Apps.Count, Apps.Count(a => a.IsEnabled));
        if (EmptyHint is not null)
            EmptyHint.Visibility = Apps.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        if (ContinueDropHint is not null)
            ContinueDropHint.Visibility = Apps.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private async void MonitorToggle_Toggled(object sender, RoutedEventArgs args)
    {
        if (_initializing) return;
        await MainWindow.CurrentWindow!.RunCommandAsync("set_monitoring", new { enabled = MonitorToggle.IsOn });
    }

    private FileOpenPicker MakePicker(params string[] suffixes)
    {
        var picker = new FileOpenPicker();
        foreach (var suffix in suffixes) picker.FileTypeFilter.Add(suffix);
        WinRT.Interop.InitializeWithWindow.Initialize(picker,
            WinRT.Interop.WindowNative.GetWindowHandle(MainWindow.CurrentWindow!));
        return picker;
    }

    private async Task AddPathAsync(string path)
    {
        if (MainWindow.CurrentWindow is null) return;
        await MainWindow.CurrentWindow.RunCommandAsync("add_app", new { path });
    }

    private async Task<List<CoreRunningApp>> FetchRunningAppsAsync()
    {
        try
        {
            var snap = await CoreClient.Current.ExecuteAsync("list_running_apps");
            return snap.RunningApps ?? new List<CoreRunningApp>();
        }
        catch
        {
            return new List<CoreRunningApp>();
        }
    }

    private async void AddApp_Click(object sender, RoutedEventArgs args)
    {
        if (MainWindow.CurrentWindow is null) return;

        bool browseRequested = false;
        CoreRunningApp? chosenApp = null;

        var listHost = new StackPanel { Spacing = 6 };
        var loadingText = new TextBlock
        {
            Text = Loc.T("dialog.add_app.loading"),
            Style = (Style)Application.Current.Resources["MutedTextStyle"],
            HorizontalAlignment = HorizontalAlignment.Center,
            Margin = new Thickness(0, 18, 0, 18)
        };
        listHost.Children.Add(loadingText);

        var dialog = new ContentDialog
        {
            Title = Loc.T("dialog.add_app.title"),
            CloseButtonText = Loc.T("common.cancel"),
            XamlRoot = XamlRoot
        };

        var browseBtn = new Button
        {
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Left,
            Padding = new Thickness(12, 9, 12, 9),
            Content = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 10,
                Children =
                {
                    new FontIcon { Glyph = "\uE8B7", FontSize = 15 },
                    new TextBlock { Text = Loc.T("dialog.add_app.browse_file"), VerticalAlignment = VerticalAlignment.Center }
                }
            }
        };
        browseBtn.Click += (_, _) => { browseRequested = true; dialog.Hide(); };

        var refreshBtn = new Button
        {
            Content = new FontIcon { Glyph = "\uE72C", FontSize = 13 },
            Background = new SolidColorBrush(Colors.Transparent),
            BorderThickness = new Thickness(0),
            Padding = new Thickness(6),
        };
        ToolTipService.SetToolTip(refreshBtn, Loc.T("dialog.add_app.refresh"));

        async Task PopulateRunningListAsync()
        {
            refreshBtn.IsEnabled = false;
            listHost.Children.Clear();
            listHost.Children.Add(new TextBlock
            {
                Text = Loc.T("dialog.add_app.loading"),
                Style = (Style)Application.Current.Resources["MutedTextStyle"],
                HorizontalAlignment = HorizontalAlignment.Center,
                Margin = new Thickness(0, 18, 0, 18)
            });

            var running = await FetchRunningAppsAsync();
            listHost.Children.Clear();
            if (running.Count == 0)
            {
                listHost.Children.Add(new TextBlock
                {
                    Text = Loc.T("dialog.add_app.empty_running"),
                    Style = (Style)Application.Current.Resources["MutedTextStyle"],
                    TextWrapping = TextWrapping.Wrap,
                    HorizontalAlignment = HorizontalAlignment.Center,
                    Margin = new Thickness(8, 20, 8, 20)
                });
                refreshBtn.IsEnabled = true;
                return;
            }

            // Show addable running apps first, then already-monitored ones dimly below.
            var ordered = running.OrderBy(r => r.AlreadyMonitored).ToList();
            foreach (var item in ordered)
            {
                var rowGrid = new Grid { ColumnSpacing = 10 };
                rowGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                rowGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

                var info = new StackPanel { Spacing = 2, VerticalAlignment = VerticalAlignment.Center };
                info.Children.Add(new TextBlock
                {
                    Text = item.DisplayName,
                    FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                    TextTrimming = TextTrimming.CharacterEllipsis
                });
                info.Children.Add(new TextBlock
                {
                    Text = item.ProcessName,
                    FontSize = 11,
                    Foreground = (Brush)Application.Current.Resources["TextFillColorSecondaryBrush"]
                });
                rowGrid.Children.Add(info);

                if (item.AlreadyMonitored)
                {
                    var addedBadge = new TextBlock
                    {
                        Text = Loc.T("dialog.add_app.already_added"),
                        FontSize = 11,
                        VerticalAlignment = VerticalAlignment.Center,
                        Foreground = (Brush)Application.Current.Resources["TextFillColorTertiaryBrush"]
                    };
                    Grid.SetColumn(addedBadge, 1);
                    rowGrid.Children.Add(addedBadge);
                }
                else if (item.HasAudioSession)
                {
                    var badge = new Border
                    {
                        CornerRadius = new CornerRadius(10),
                        Padding = new Thickness(8, 2, 8, 2),
                        VerticalAlignment = VerticalAlignment.Center,
                        Background = (Brush)Application.Current.Resources["AccentFillColorDefaultBrush"],
                        Child = new TextBlock
                        {
                            Text = Loc.T("dialog.add_app.audio_badge"),
                            FontSize = 11,
                            Foreground = new SolidColorBrush(Colors.White)
                        }
                    };
                    Grid.SetColumn(badge, 1);
                    rowGrid.Children.Add(badge);
                }

                var rowBtn = new Button
                {
                    HorizontalAlignment = HorizontalAlignment.Stretch,
                    HorizontalContentAlignment = HorizontalAlignment.Stretch,
                    Padding = new Thickness(12, 8, 12, 8),
                    IsEnabled = !item.AlreadyMonitored,
                    Content = rowGrid
                };
                var captured = item;
                rowBtn.Click += (_, _) => { chosenApp = captured; dialog.Hide(); };
                listHost.Children.Add(rowBtn);
            }
            refreshBtn.IsEnabled = true;
        }

        refreshBtn.Click += async (_, _) => await PopulateRunningListAsync();

        var sectionHeader = new Grid();
        sectionHeader.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        sectionHeader.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        sectionHeader.Children.Add(new TextBlock
        {
            Text = Loc.T("dialog.add_app.running_section"),
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
            VerticalAlignment = VerticalAlignment.Center
        });
        Grid.SetColumn(refreshBtn, 1);
        sectionHeader.Children.Add(refreshBtn);

        var scroll = new ScrollViewer
        {
            MaxHeight = 270,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            Content = listHost
        };

        var root = new StackPanel { Spacing = 12, MinWidth = 380 };
        root.Children.Add(browseBtn);
        root.Children.Add(sectionHeader);
        root.Children.Add(scroll);
        dialog.Content = root;
        dialog.Opened += async (_, _) => await PopulateRunningListAsync();

        await dialog.ShowAsync();

        if (browseRequested)
        {
            var file = await MakePicker(".lnk", ".exe").PickSingleFileAsync();
            if (file is not null) await AddPathAsync(file.Path);
        }
        else if (chosenApp is not null)
        {
            await MainWindow.CurrentWindow.RunCommandAsync("add_app_process", new
            {
                display_name = chosenApp.DisplayName,
                process_name = chosenApp.ProcessName,
                executable_path = string.IsNullOrWhiteSpace(chosenApp.ExecutablePath) ? null : chosenApp.ExecutablePath
            });
        }
    }

    private void SetDropFeedback(bool active)
    {
        DropActiveOutline.Visibility = active ? Visibility.Visible : Visibility.Collapsed;
    }

    private void DropZone_DragEnter(object sender, DragEventArgs args)
    {
        DropZone_DragOver(sender, args);
    }

    private void DropZone_DragOver(object sender, DragEventArgs args)
    {
        bool hasFiles = args.DataView.Contains(StandardDataFormats.StorageItems);
        args.AcceptedOperation = hasFiles ? DataPackageOperation.Copy : DataPackageOperation.None;
        SetDropFeedback(hasFiles);
        if (hasFiles)
        {
            args.DragUIOverride.Caption = Loc.T("overview.drag_caption");
            args.DragUIOverride.IsCaptionVisible = true;
        }
    }

    private void DropZone_DragLeave(object sender, DragEventArgs args)
    {
        SetDropFeedback(false);
    }

    private async void DropZone_Drop(object sender, DragEventArgs args)
    {
        SetDropFeedback(false);
        if (!args.DataView.Contains(StandardDataFormats.StorageItems)) return;
        var items = await args.DataView.GetStorageItemsAsync();
        foreach (var item in items)
        {
            if (item is not StorageFile file) continue;
            var suffix = System.IO.Path.GetExtension(file.Path).ToLowerInvariant();
            if (suffix is ".lnk" or ".exe")
                await AddPathAsync(file.Path);
        }
    }

    private static Color ParseHexColor(string? hex)
    {
        try
        {
            var cleaned = (hex ?? "#636366").Trim().TrimStart('#');
            if (cleaned.Length == 6)
            {
                return Color.FromArgb(255,
                    Convert.ToByte(cleaned[..2], 16),
                    Convert.ToByte(cleaned.Substring(2, 2), 16),
                    Convert.ToByte(cleaned.Substring(4, 2), 16));
            }
        }
        catch { }
        return Color.FromArgb(255, 99, 99, 102);
    }

    private static string ToHexColor(Color c) => $"#{c.R:X2}{c.G:X2}{c.B:X2}";

    private async void EditApp_Click(object sender, RoutedEventArgs args)
    {
        if (sender is not FrameworkElement { Tag: string proc }) return;
        var app = Apps.FirstOrDefault(x => x.ProcessName.Equals(proc, StringComparison.OrdinalIgnoreCase));
        if (app is null || MainWindow.CurrentWindow is null) return;

        // Mutable draft state inside the profile-style modal (Cancel leaves everything untouched).
        string draftColorHex = string.IsNullOrWhiteSpace(app.IconColor) ? "#636366" : app.IconColor;
        string draftProcess = app.ProcessName;
        string? draftExePath = null;
        string? pendingCustomImage = null;
        string? pendingExtractSource = null;
        bool pendingExtractIcon = false;
        bool pendingClearIcon = false;
        bool usingImage = app.AvatarImage is not null;

        // --- 1. Top Centered Avatar Hero (76x76 + bottom-right edit badge) ---
        var solidAvatarBorder = new Border
        {
            Width = 76,
            Height = 76,
            CornerRadius = new CornerRadius(38),
            Background = new SolidColorBrush(ParseHexColor(draftColorHex)),
            Visibility = usingImage ? Visibility.Collapsed : Visibility.Visible
        };
        var solidAvatarLetter = new TextBlock
        {
            Text = app.AvatarLetter,
            Foreground = new SolidColorBrush(Colors.White),
            FontSize = 26,
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center
        };
        solidAvatarBorder.Child = solidAvatarLetter;

        var previewImage = new Image
        {
            Width = 76,
            Height = 76,
            Stretch = Stretch.Uniform,
            Source = app.AvatarImage,
            Visibility = usingImage ? Visibility.Visible : Visibility.Collapsed
        };

        var avatarStatusNote = new TextBlock
        {
            FontSize = 12,
            Style = (Style)Application.Current.Resources["MutedTextStyle"],
            HorizontalAlignment = HorizontalAlignment.Center,
            Visibility = Visibility.Collapsed
        };

        var nameBox = new TextBox
        {
            Header = Loc.T("dialog.edit.name_header"),
            Text = app.DisplayName
        };

        var labelBox = new TextBox
        {
            Header = Loc.T("dialog.edit.letter_header"),
            Text = app.IconChar,
            MaxLength = 2,
            PlaceholderText = app.DisplayName.Length > 0 ? app.DisplayName[..1] : "A"
        };

        void RefreshAvatarPreview()
        {
            solidAvatarBorder.Background = new SolidColorBrush(ParseHexColor(draftColorHex));
            var labelText = !string.IsNullOrWhiteSpace(labelBox.Text)
                ? labelBox.Text.Trim()
                : (!string.IsNullOrWhiteSpace(nameBox.Text) ? nameBox.Text.Trim()[..1] : "?");
            solidAvatarLetter.Text = labelText;
            solidAvatarBorder.Visibility = usingImage ? Visibility.Collapsed : Visibility.Visible;
            previewImage.Visibility = usingImage ? Visibility.Visible : Visibility.Collapsed;
        }

        nameBox.TextChanged += (_, _) => RefreshAvatarPreview();
        labelBox.TextChanged += (_, _) => RefreshAvatarPreview();

        // --- Inline Visual Swatch & ColorPicker Panel (shown when using solid color avatar) ---
        var colorPanel = new StackPanel
        {
            Spacing = 10,
            Visibility = usingImage ? Visibility.Collapsed : Visibility.Visible
        };
        var swatchRow = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        var swatchBorders = new List<(string Hex, Border Ring)>();

        void RefreshSwatchSelection()
        {
            foreach (var (hex, ring) in swatchBorders)
            {
                bool active = hex.Equals(draftColorHex, StringComparison.OrdinalIgnoreCase);
                ring.BorderThickness = new Thickness(active ? 2 : 1);
                ring.BorderBrush = active
                    ? (Brush)Application.Current.Resources["TextFillColorPrimaryBrush"]
                    : (Brush)Application.Current.Resources["CardStrokeColorDefaultBrush"];
            }
        }

        foreach (var hex in PresetAvatarColors)
        {
            var inner = new Border
            {
                Width = 22,
                Height = 22,
                CornerRadius = new CornerRadius(11),
                Background = new SolidColorBrush(ParseHexColor(hex))
            };
            var ring = new Border
            {
                Width = 28,
                Height = 28,
                CornerRadius = new CornerRadius(14),
                Padding = new Thickness(2),
                Child = inner
            };
            var capturedHex = hex;
            var btn = new Button
            {
                Padding = new Thickness(0),
                Background = new SolidColorBrush(Colors.Transparent),
                BorderThickness = new Thickness(0),
                CornerRadius = new CornerRadius(14),
                Content = ring
            };
            btn.Click += (_, _) =>
            {
                draftColorHex = capturedHex;
                usingImage = false;
                pendingClearIcon = true;
                pendingCustomImage = null;
                pendingExtractIcon = false;
                RefreshSwatchSelection();
                RefreshAvatarPreview();
            };
            swatchBorders.Add((hex, ring));
            swatchRow.Children.Add(btn);
        }

        // Custom WinUI ColorPicker Flyout button
        var customColorPicker = new ColorPicker
        {
            Color = ParseHexColor(draftColorHex),
            IsAlphaEnabled = false,
            IsMoreButtonVisible = false,
            IsColorSliderVisible = true,
            IsColorChannelTextInputVisible = false,
            IsHexInputVisible = false,
            IsAlphaSliderVisible = false,
            IsAlphaTextInputVisible = false
        };
        customColorPicker.ColorChanged += (_, e) =>
        {
            draftColorHex = ToHexColor(e.NewColor);
            usingImage = false;
            pendingClearIcon = true;
            pendingCustomImage = null;
            pendingExtractIcon = false;
            RefreshSwatchSelection();
            RefreshAvatarPreview();
        };
        var pickerFlyout = new Flyout { Content = customColorPicker };
        var pickerBtn = new Button
        {
            Width = 28,
            Height = 28,
            Padding = new Thickness(0),
            CornerRadius = new CornerRadius(14),
            Content = new FontIcon { Glyph = "\uE790", FontSize = 13 },
            Flyout = pickerFlyout
        };
        ToolTipService.SetToolTip(pickerBtn, Loc.T("dialog.edit.custom_color_tooltip"));
        swatchRow.Children.Add(pickerBtn);
        RefreshSwatchSelection();

        colorPanel.Children.Add(new TextBlock
        {
            Text = Loc.T("dialog.edit.color_section"),
            FontSize = 12,
            Foreground = (Brush)Application.Current.Resources["TextFillColorSecondaryBrush"]
        });
        colorPanel.Children.Add(swatchRow);
        colorPanel.Children.Add(labelBox);

        // --- Avatar Edit MenuFlyout (Choose Image / Extract App Icon / Solid Color) ---
        var avatarMenu = new MenuFlyout { Placement = Microsoft.UI.Xaml.Controls.Primitives.FlyoutPlacementMode.Bottom };
        var chooseImageItem = new MenuFlyoutItem
        {
            Text = Loc.T("dialog.avatar.custom"),
            Icon = new SymbolIcon(Symbol.Pictures)
        };
        chooseImageItem.Click += async (_, _) =>
        {
            var file = await MakePicker(".png", ".jpg", ".jpeg", ".ico", ".webp").PickSingleFileAsync();
            if (file is null) return;
            pendingCustomImage = file.Path;
            pendingExtractIcon = false;
            pendingExtractSource = null;
            pendingClearIcon = false;
            try
            {
                previewImage.Source = new BitmapImage(new Uri(file.Path));
                usingImage = true;
            }
            catch { }
            colorPanel.Visibility = Visibility.Collapsed;
            avatarStatusNote.Visibility = Visibility.Collapsed;
            RefreshAvatarPreview();
        };

        var extractIconItem = new MenuFlyoutItem
        {
            Text = Loc.T("dialog.avatar.extract"),
            Icon = new SymbolIcon(Symbol.Refresh)
        };
        extractIconItem.Click += async (_, _) =>
        {
            bool needsFile = string.IsNullOrWhiteSpace(draftExePath) &&
                (app.Resolution == "legacy" || app.Resolution == "manual");
            if (needsFile)
            {
                var source = await MakePicker(".lnk", ".exe").PickSingleFileAsync();
                if (source is null) return;
                pendingExtractSource = source.Path;
            }
            else if (!string.IsNullOrWhiteSpace(draftExePath))
            {
                pendingExtractSource = draftExePath;
            }
            pendingExtractIcon = true;
            pendingCustomImage = null;
            pendingClearIcon = false;
            colorPanel.Visibility = Visibility.Collapsed;
            avatarStatusNote.Text = Loc.T("dialog.edit.extract_pending_note");
            avatarStatusNote.Visibility = Visibility.Visible;
        };

        var solidColorItem = new MenuFlyoutItem
        {
            Text = Loc.T("dialog.avatar.solid_color"),
            Icon = new FontIcon { Glyph = "\uE790" }
        };
        solidColorItem.Click += (_, _) =>
        {
            usingImage = false;
            pendingClearIcon = true;
            pendingCustomImage = null;
            pendingExtractIcon = false;
            pendingExtractSource = null;
            colorPanel.Visibility = Visibility.Visible;
            avatarStatusNote.Visibility = Visibility.Collapsed;
            RefreshAvatarPreview();
        };

        avatarMenu.Items.Add(chooseImageItem);
        avatarMenu.Items.Add(extractIconItem);
        avatarMenu.Items.Add(solidColorItem);

        var avatarEditBadge = new Button
        {
            Width = 28,
            Height = 28,
            Padding = new Thickness(0),
            CornerRadius = new CornerRadius(14),
            HorizontalAlignment = HorizontalAlignment.Right,
            VerticalAlignment = VerticalAlignment.Bottom,
            CenterPoint = new Vector3(14f, 14f, 0f),
            ScaleTransition = new Vector3Transition { Duration = TimeSpan.FromMilliseconds(150) },
            Style = (Style)Application.Current.Resources["AccentButtonStyle"],
            Content = new FontIcon { Glyph = "\uE70F", FontSize = 12 },
            Flyout = avatarMenu
        };
        avatarEditBadge.PointerEntered += HoverScale_PointerEntered;
        avatarEditBadge.PointerExited += HoverScale_PointerExited;
        avatarEditBadge.PointerPressed += HoverScale_PointerPressed;
        avatarEditBadge.PointerReleased += HoverScale_PointerReleased;
        ToolTipService.SetToolTip(avatarEditBadge, Loc.T("dialog.avatar.title"));

        var avatarHero = new Grid
        {
            Width = 82,
            Height = 82,
            HorizontalAlignment = HorizontalAlignment.Center
        };
        var avatarCanvas = new Grid
        {
            Width = 76,
            Height = 76,
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center
        };
        avatarCanvas.Children.Add(solidAvatarBorder);
        avatarCanvas.Children.Add(previewImage);
        avatarHero.Children.Add(avatarCanvas);
        avatarHero.Children.Add(avatarEditBadge);

        // --- 2. Process Selector (Auto-detect running / Browse file / optional manual toggle) ---
        var processDisplayText = new TextBlock
        {
            Text = draftProcess,
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
            VerticalAlignment = VerticalAlignment.Center
        };
        var processPill = new Border
        {
            Background = (Brush)Application.Current.Resources["CardBackgroundFillColorDefaultBrush"],
            BorderBrush = (Brush)Application.Current.Resources["CardStrokeColorDefaultBrush"],
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(6),
            Padding = new Thickness(12, 8, 12, 8),
            Child = processDisplayText
        };

        var manualProcessBox = new TextBox
        {
            Text = draftProcess,
            PlaceholderText = Loc.T("dialog.edit.proc_placeholder"),
            Visibility = Visibility.Collapsed
        };
        manualProcessBox.TextChanged += (_, _) =>
        {
            draftProcess = manualProcessBox.Text.Trim();
            processDisplayText.Text = draftProcess;
        };

        var processHint = new TextBlock
        {
            FontSize = 12,
            Style = (Style)Application.Current.Resources["MutedTextStyle"],
            Visibility = Visibility.Collapsed,
            TextWrapping = TextWrapping.Wrap
        };

        // Auto-detect running apps Flyout
        var runningFlyoutList = new StackPanel { Spacing = 4, MinWidth = 300 };
        var runningFlyout = new Flyout
        {
            Content = new ScrollViewer
            {
                MaxHeight = 240,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                Content = runningFlyoutList
            }
        };

        var autoDetectBtn = new Button
        {
            Content = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 6,
                Children =
                {
                    new FontIcon { Glyph = "\uE945", FontSize = 13 },
                    new TextBlock { Text = Loc.T("dialog.edit.auto_detect_btn") }
                }
            },
            Flyout = runningFlyout
        };
        runningFlyout.Opening += async (_, _) =>
        {
            runningFlyoutList.Children.Clear();
            runningFlyoutList.Children.Add(new TextBlock
            {
                Text = Loc.T("dialog.add_app.loading"),
                Style = (Style)Application.Current.Resources["MutedTextStyle"],
                Margin = new Thickness(8)
            });
            var running = await FetchRunningAppsAsync();
            runningFlyoutList.Children.Clear();
            if (running.Count == 0)
            {
                runningFlyoutList.Children.Add(new TextBlock
                {
                    Text = Loc.T("dialog.edit.no_running_apps"),
                    Style = (Style)Application.Current.Resources["MutedTextStyle"],
                    Margin = new Thickness(8),
                    TextWrapping = TextWrapping.Wrap
                });
                return;
            }
            foreach (var item in running)
            {
                var g = new Grid { ColumnSpacing = 8 };
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
                g.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
                var stack = new StackPanel { Spacing = 1 };
                stack.Children.Add(new TextBlock { Text = item.DisplayName, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
                stack.Children.Add(new TextBlock
                {
                    Text = item.ProcessName,
                    FontSize = 11,
                    Foreground = (Brush)Application.Current.Resources["TextFillColorSecondaryBrush"]
                });
                g.Children.Add(stack);
                if (item.HasAudioSession)
                {
                    var pill = new Border
                    {
                        CornerRadius = new CornerRadius(9),
                        Padding = new Thickness(7, 2, 7, 2),
                        VerticalAlignment = VerticalAlignment.Center,
                        Background = (Brush)Application.Current.Resources["AccentFillColorDefaultBrush"],
                        Child = new TextBlock
                        {
                            Text = Loc.T("dialog.add_app.audio_badge"),
                            FontSize = 10,
                            Foreground = new SolidColorBrush(Colors.White)
                        }
                    };
                    Grid.SetColumn(pill, 1);
                    g.Children.Add(pill);
                }
                var pickBtn = new Button
                {
                    HorizontalAlignment = HorizontalAlignment.Stretch,
                    HorizontalContentAlignment = HorizontalAlignment.Stretch,
                    Background = new SolidColorBrush(Colors.Transparent),
                    BorderThickness = new Thickness(0),
                    Padding = new Thickness(10, 6, 10, 6),
                    Content = g
                };
                var captured = item;
                pickBtn.Click += (_, _) =>
                {
                    draftProcess = captured.ProcessName;
                    draftExePath = string.IsNullOrWhiteSpace(captured.ExecutablePath) ? null : captured.ExecutablePath;
                    processDisplayText.Text = draftProcess;
                    manualProcessBox.Text = draftProcess;
                    processHint.Visibility = Visibility.Collapsed;
                    runningFlyout.Hide();
                };
                runningFlyoutList.Children.Add(pickBtn);
            }
        };

        var browseProcBtn = new Button
        {
            Content = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 6,
                Children =
                {
                    new FontIcon { Glyph = "\uE8B7", FontSize = 13 },
                    new TextBlock { Text = Loc.T("dialog.edit.browse_proc_btn") }
                }
            }
        };
        browseProcBtn.Click += async (_, _) =>
        {
            var file = await MakePicker(".lnk", ".exe").PickSingleFileAsync();
            if (file is null) return;
            try
            {
                var snap = await CoreClient.Current.ExecuteAsync("resolve_app_preview", new { path = file.Path });
                if (snap.ResolvedCandidate is not null)
                {
                    draftProcess = snap.ResolvedCandidate.ProcessName;
                    draftExePath = snap.ResolvedCandidate.ExecutablePath;
                    processDisplayText.Text = draftProcess;
                    manualProcessBox.Text = draftProcess;
                    processHint.Visibility = Visibility.Collapsed;
                }
            }
            catch (Exception ex)
            {
                processHint.Text = ex.Message;
                processHint.Visibility = Visibility.Visible;
            }
        };

        var manualToggleLink = new HyperlinkButton
        {
            Content = Loc.T("dialog.edit.manual_proc_link"),
            FontSize = 12,
            Padding = new Thickness(0, 2, 0, 2)
        };
        manualToggleLink.Click += (_, _) =>
        {
            bool showManual = manualProcessBox.Visibility != Visibility.Visible;
            manualProcessBox.Visibility = showManual ? Visibility.Visible : Visibility.Collapsed;
            processPill.Visibility = showManual ? Visibility.Collapsed : Visibility.Visible;
        };

        var processActions = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8 };
        processActions.Children.Add(autoDetectBtn);
        processActions.Children.Add(browseProcBtn);

        var processSection = new StackPanel { Spacing = 8 };
        processSection.Children.Add(new TextBlock
        {
            Text = Loc.T("dialog.edit.proc_header"),
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold
        });
        processSection.Children.Add(processPill);
        processSection.Children.Add(manualProcessBox);
        processSection.Children.Add(processActions);
        processSection.Children.Add(processHint);
        processSection.Children.Add(manualToggleLink);

        var fields = new StackPanel { Spacing = 14, MinWidth = 360 };
        fields.Children.Add(avatarHero);
        fields.Children.Add(avatarStatusNote);
        fields.Children.Add(colorPanel);
        fields.Children.Add(nameBox);
        fields.Children.Add(processSection);

        var dialog = new ContentDialog
        {
            Title = Loc.T("dialog.edit.title"),
            Content = new ScrollViewer
            {
                MaxHeight = 460,
                VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
                Content = fields
            },
            PrimaryButtonText = Loc.T("common.save"),
            CloseButtonText = Loc.T("common.cancel"),
            DefaultButton = ContentDialogButton.Primary,
            XamlRoot = XamlRoot
        };

        var result = await dialog.ShowAsync();
        if (result != ContentDialogResult.Primary) return;

        bool edited = await MainWindow.CurrentWindow.RunCommandAsync("edit_app", new
        {
            old_process_name = proc,
            display_name = nameBox.Text,
            process_name = draftProcess,
            icon_char = labelBox.Text,
            icon_color = draftColorHex,
            clear_icon = pendingClearIcon,
            executable_path = draftExePath
        });
        if (!edited) return;

        if (!string.IsNullOrWhiteSpace(pendingCustomImage))
        {
            await MainWindow.CurrentWindow.RunCommandAsync("set_app_icon", new
            {
                process_name = draftProcess,
                path = pendingCustomImage
            });
        }
        else if (pendingExtractIcon)
        {
            if (!string.IsNullOrWhiteSpace(pendingExtractSource))
            {
                await MainWindow.CurrentWindow.RunCommandAsync("reset_app_icon", new
                {
                    process_name = draftProcess,
                    path = pendingExtractSource
                });
            }
            else
            {
                await MainWindow.CurrentWindow.RunCommandAsync("reset_app_icon", new
                {
                    process_name = draftProcess
                });
            }
        }
    }

    private void BadgeHoverScale_PointerEntered(object sender, PointerRoutedEventArgs e)
    {
        if (sender is UIElement el)
            el.Scale = new Vector3(1.18f, 1.18f, 1f);
    }

    private void BadgeHoverScale_PointerReleased(object sender, PointerRoutedEventArgs e)
    {
        if (sender is UIElement el)
            el.Scale = new Vector3(1.18f, 1.18f, 1f);
    }

    private void HoverScale_PointerEntered(object sender, PointerRoutedEventArgs e)
    {
        if (sender is UIElement el)
            el.Scale = new Vector3(1.08f, 1.08f, 1f);
    }

    private void HoverScale_PointerExited(object sender, PointerRoutedEventArgs e)
    {
        if (sender is UIElement el)
            el.Scale = Vector3.One;
    }

    private void HoverScale_PointerPressed(object sender, PointerRoutedEventArgs e)
    {
        if (sender is UIElement el)
            el.Scale = new Vector3(0.96f, 0.96f, 1f);
    }

    private void HoverScale_PointerReleased(object sender, PointerRoutedEventArgs e)
    {
        if (sender is UIElement el)
            el.Scale = new Vector3(1.08f, 1.08f, 1f);
    }

    private async void RemoveApp_Click(object sender, RoutedEventArgs args)
    {
        if (sender is FrameworkElement { Tag: string proc })
            await MainWindow.CurrentWindow!.RunCommandAsync("remove_app", new { process_name = proc });
    }
}
