using System;
using System.Collections.Generic;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Knock.UI.Services;
using Knock.UI.State;

namespace Knock.UI.Pages;

public sealed partial class AppearancePage : Page, IBackendRefreshable
{
    private readonly PrototypeState _state = PrototypeState.Current;
    private bool _initializing = true;
    private CancellationTokenSource? _durationDelay;

    public AppearancePage()
    {
        InitializeComponent();
        RefreshFromState();
        Unloaded += (_, _) => _durationDelay?.Cancel();
    }

    public void RefreshFromState()
    {
        _initializing = true;
        ApplyLocalization();
        var posIdx = _state.Position switch
        {
            "左上角" => 0, "右上角" => 1, "左下角" => 2, _ => 3
        };
        PositionCombo.SelectedIndex = -1;
        PositionCombo.SelectedIndex = posIdx;
        DurationSlider.Value = _state.DurationSeconds;
        DurationText.Text = Loc.F("common.seconds_fmt", _state.DurationSeconds);
        SoundToggle.IsOn = _state.SoundEnabled;
        PinToggle.IsOn = _state.PinUntilClick;
        RefreshDurationAvailability();
        _initializing = false;
    }

    private void ApplyLocalization()
    {
        PageTitleText.Text = Loc.T("appearance.title");
        PageSubtitleText.Text = Loc.T("appearance.subtitle");
        DisplaySectionHeader.Text = Loc.T("appearance.section_header");
        PositionCard.Header = Loc.T("appearance.pos_header");
        PositionCard.Description = Loc.T("appearance.pos_desc");
        PosTopLeftItem.Content = Loc.T("appearance.pos_top_left");
        PosTopRightItem.Content = Loc.T("appearance.pos_top_right");
        PosBottomLeftItem.Content = Loc.T("appearance.pos_bottom_left");
        PosBottomRightItem.Content = Loc.T("appearance.pos_bottom_right");
        DurationCard.Header = Loc.T("appearance.duration_header");
        SoundCard.Header = Loc.T("appearance.sound_header");
        SoundCard.Description = Loc.T("appearance.sound_desc");
        SoundToggle.OnContent = Loc.T("common.on");
        SoundToggle.OffContent = Loc.T("common.off");
        PinCard.Header = Loc.T("appearance.pin_header");
        PinCard.Description = Loc.T("appearance.pin_desc");
        PinToggle.OnContent = Loc.T("common.on");
        PinToggle.OffContent = Loc.T("common.off");
    }

    private void RefreshDurationAvailability()
    {
        DurationSlider.IsEnabled = !PinToggle.IsOn;
        DurationCard.Description = PinToggle.IsOn
            ? Loc.T("appearance.duration_disabled_desc")
            : Loc.T("appearance.duration_desc");
    }

    private Task<bool> SaveAsync(string key, object value) =>
        MainWindow.CurrentWindow!.RunCommandAsync("patch_settings",
            new { values = new Dictionary<string, object> { [key] = value } });

    private async void PositionCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_initializing || PositionCombo is null) return;
        string[] choices = ["左上", "右上", "左下", "右下"];
        await SaveAsync("position", choices[Math.Clamp(PositionCombo.SelectedIndex, 0, 3)]);
    }

    private async void DurationSlider_ValueChanged(object sender, RangeBaseValueChangedEventArgs e)
    {
        if (_initializing || DurationText is null) return;
        var duration = (int)e.NewValue;
        DurationText.Text = Loc.F("common.seconds_fmt", duration);
        _durationDelay?.Cancel();
        var delay = _durationDelay = new CancellationTokenSource();
        try
        {
            await Task.Delay(220, delay.Token);
            if (!delay.IsCancellationRequested)
                await SaveAsync("duration", duration);
        }
        catch (TaskCanceledException) { }
    }

    private async void SoundToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (!_initializing) await SaveAsync("sound_enabled", SoundToggle.IsOn);
    }

    private async void PinToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (_initializing) return;
        RefreshDurationAvailability();
        await SaveAsync("pin_until_click", PinToggle.IsOn);
    }
}
