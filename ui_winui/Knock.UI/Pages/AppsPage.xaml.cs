using System;
using System.Collections.ObjectModel;
using System.Collections.Specialized;
using System.ComponentModel;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Storage.Pickers;
using Knock.UI.Models;
using Knock.UI.State;

namespace Knock.UI.Pages;

public sealed partial class AppsPage : Page
{
    public ObservableCollection<MonitoredApp> Apps => PrototypeState.Current.Apps;

    public AppsPage()
    {
        InitializeComponent();
        Loaded += (_, _) =>
        {
            Apps.CollectionChanged += AppsChanged;
            foreach (var a in Apps) a.PropertyChanged += AppChanged;
            UpdateEmptyState();
        };
        Unloaded += (_, _) =>
        {
            Apps.CollectionChanged -= AppsChanged;
            foreach (var a in Apps) a.PropertyChanged -= AppChanged;
        };
        UpdateEmptyState();
    }

    private void AppsChanged(object? sender, NotifyCollectionChangedEventArgs e)
    {
        if (e.NewItems is not null)
            foreach (MonitoredApp a in e.NewItems) a.PropertyChanged += AppChanged;
        if (e.OldItems is not null)
            foreach (MonitoredApp a in e.OldItems) a.PropertyChanged -= AppChanged;
        UpdateEmptyState();
    }

    private async void AppChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName != nameof(MonitoredApp.IsEnabled) ||
            PrototypeState.Current.IsHydrating || sender is not MonitoredApp app) return;
        await MainWindow.CurrentWindow!.RunCommandAsync("set_app_enabled", new
        {
            process_name = app.ProcessName,
            enabled = app.IsEnabled
        });
    }

    private void UpdateEmptyState()
    {
        if (EmptyHint is not null)
            EmptyHint.Visibility = Apps.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
    }

    private async void AddApp_Click(object sender, RoutedEventArgs e)
    {
        if (MainWindow.CurrentWindow is null) return;
        var picker = new FileOpenPicker();
        picker.FileTypeFilter.Add(".exe");
        WinRT.Interop.InitializeWithWindow.Initialize(picker,
            WinRT.Interop.WindowNative.GetWindowHandle(MainWindow.CurrentWindow));
        var file = await picker.PickSingleFileAsync();
        if (file is not null)
            await MainWindow.CurrentWindow.RunCommandAsync("add_app", new { path = file.Path });
    }

    private async void RemoveApp_Click(object sender, RoutedEventArgs e)
    {
        if (sender is Button button && button.Tag is string proc)
            await MainWindow.CurrentWindow!.RunCommandAsync("remove_app", new { process_name = proc });
    }
}
