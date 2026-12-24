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
    private static readonly string[] TemplateValues = ["macos", "win11"];
    private static readonly int[] BlurOpacityValues = [20, 50, 80];
    private static readonly string[] PositionValues = ["左上", "顶部", "右上", "左下", "底部", "右下", "自定义"];
    private static readonly string[] StackModeValues = ["stack", "list"];
    private static readonly string[] AnimationValues = ["slide", "fade", "pop"];
    private static readonly string[] SlideDirectionValues = ["auto", "top", "bottom", "left", "right"];

    private readonly PrototypeState _state = PrototypeState.Current;
    private bool _initializing = true;
    private CancellationTokenSource? _durationDelay;
    private CancellationTokenSource? _editorPoll;

    public AppearancePage()
    {
        InitializeComponent();
        RefreshFromState();
        Unloaded += (_, _) =>
        {
            _durationDelay?.Cancel();
            _editorPoll?.Cancel();
        };
    }

    public void RefreshFromState()
    {
        _initializing = true;
        ApplyLocalization();

        int tmplIdx = Array.IndexOf(TemplateValues, _state.PopupTemplate);
        if (tmplIdx < 0) tmplIdx = 0;
        PopupTemplateCombo.SelectedIndex = -1;
        PopupTemplateCombo.SelectedIndex = tmplIdx;

        TranslucentToggle.IsOn = _state.PopupTranslucent;
        GlassExpander.IsExpanded = _state.PopupTranslucent;
        int blurIdx = Array.IndexOf(BlurOpacityValues, _state.PopupBlurOpacity);
        if (blurIdx < 0) blurIdx = 1; // 50 (适中)
        BlurOpacityCombo.SelectedIndex = -1;
        BlurOpacityCombo.SelectedIndex = blurIdx;
        RefreshGlassAvailability();

        int posIdx = Array.IndexOf(PositionValues, _state.Position);
        if (posIdx < 0) posIdx = 2; // 右上
        PositionCombo.SelectedIndex = -1;
        PositionCombo.SelectedIndex = posIdx;

        int stackIdx = Array.IndexOf(StackModeValues, _state.StackMode);
        if (stackIdx < 0) stackIdx = 0;
        StackModeCombo.SelectedIndex = -1;
        StackModeCombo.SelectedIndex = stackIdx;

        int animIdx = Array.IndexOf(AnimationValues, _state.EnterAnimation);
        if (animIdx < 0) animIdx = 0;
        EnterAnimationCombo.SelectedIndex = -1;
        EnterAnimationCombo.SelectedIndex = animIdx;

        int dirIdx = Array.IndexOf(SlideDirectionValues, _state.SlideDirection);
        if (dirIdx < 0) dirIdx = 0;
        SlideDirectionCombo.SelectedIndex = -1;
        SlideDirectionCombo.SelectedIndex = dirIdx;

        SlideDirectionCard.Visibility = _state.EnterAnimation == "slide"
            ? Visibility.Visible
            : Visibility.Collapsed;

        DurationSlider.Value = _state.DurationSeconds;
        DurationText.Text = Loc.F("common.seconds_fmt", _state.DurationSeconds);
        SoundToggle.IsOn = _state.SoundEnabled;
        PinToggle.IsOn = _state.PinUntilClick;
        RefreshDurationAvailability();
        UpdatePositionSummary();
        _initializing = false;
    }

    private void ApplyLocalization()
    {
        PageTitleText.Text = Loc.T("appearance.title");
        PageSubtitleText.Text = Loc.T("appearance.subtitle");
        PreviewPopupsButtonText.Text = Loc.T("appearance.preview_btn");

        StyleSectionHeader.Text = Loc.T("appearance.style_section_header");
        PopupTemplateCard.Header = Loc.T("appearance.template_header");
        PopupTemplateCard.Description = Loc.T("appearance.template_desc");
        TemplateMacOsItem.Content = Loc.T("appearance.template_macos");
        TemplateWin11Item.Content = Loc.T("appearance.template_win11");

        TranslucentHeaderText.Text = Loc.T("appearance.translucent_header");
        TranslucentDescText.Text = Loc.T("appearance.translucent_desc");
        TranslucentToggle.OnContent = Loc.T("common.on");
        TranslucentToggle.OffContent = Loc.T("common.off");
        BlurLevelHeaderText.Text = Loc.T("appearance.blur_level_header");
        BlurLevelDescText.Text = Loc.T("appearance.blur_level_desc");
        BlurLevelLightItem.Content = Loc.T("appearance.blur_level_light");
        BlurLevelBalancedItem.Content = Loc.T("appearance.blur_level_balanced");
        BlurLevelSoftItem.Content = Loc.T("appearance.blur_level_soft");

        PositionSectionHeader.Text = Loc.T("appearance.pos_section_header");
        PositionCard.Header = Loc.T("appearance.pos_header");
        PosTopLeftItem.Content = Loc.T("appearance.pos_top_left");
        PosTopCenterItem.Content = Loc.T("appearance.pos_top_center");
        PosTopRightItem.Content = Loc.T("appearance.pos_top_right");
        PosBottomLeftItem.Content = Loc.T("appearance.pos_bottom_left");
        PosBottomCenterItem.Content = Loc.T("appearance.pos_bottom_center");
        PosBottomRightItem.Content = Loc.T("appearance.pos_bottom_right");
        PosCustomItem.Content = Loc.T("appearance.pos_custom");
        CustomizeLayoutButton.Content = Loc.T("appearance.customize_btn");

        MotionSectionHeader.Text = Loc.T("appearance.motion_section_header");
        StackModeCard.Header = Loc.T("appearance.stack_mode_header");
        StackModeCard.Description = Loc.T("appearance.stack_mode_desc");
        StackModeStackItem.Content = Loc.T("appearance.stack_mode_stack");
        StackModeListItem.Content = Loc.T("appearance.stack_mode_list");

        EnterAnimationCard.Header = Loc.T("appearance.anim_header");
        EnterAnimationCard.Description = Loc.T("appearance.anim_desc");
        AnimSlideItem.Content = Loc.T("appearance.anim_slide");
        AnimFadeItem.Content = Loc.T("appearance.anim_fade");
        AnimPopItem.Content = Loc.T("appearance.anim_pop");

        SlideDirectionCard.Header = Loc.T("appearance.slide_dir_header");
        SlideDirectionCard.Description = Loc.T("appearance.slide_dir_desc");
        DirAutoItem.Content = Loc.T("appearance.slide_dir_auto");
        DirTopItem.Content = Loc.T("appearance.slide_dir_top");
        DirBottomItem.Content = Loc.T("appearance.slide_dir_bottom");
        DirLeftItem.Content = Loc.T("appearance.slide_dir_left");
        DirRightItem.Content = Loc.T("appearance.slide_dir_right");

        DisplaySectionHeader.Text = Loc.T("appearance.section_header");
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

    private void UpdatePositionSummary()
    {
        string label = _state.Position switch
        {
            "左上" => Loc.T("appearance.pos_top_left"),
            "顶部" => Loc.T("appearance.pos_top_center"),
            "右上" => Loc.T("appearance.pos_top_right"),
            "左下" => Loc.T("appearance.pos_bottom_left"),
            "底部" => Loc.T("appearance.pos_bottom_center"),
            "自定义" => Loc.T("appearance.pos_custom"),
            _ => Loc.T("appearance.pos_bottom_right")
        };
        int pct = (int)Math.Round(_state.PopupScale * 100.0);
        PositionCard.Description = Loc.F("appearance.pos_summary_fmt", label, pct);
    }

    private void RefreshGlassAvailability()
    {
        bool enabled = TranslucentToggle.IsOn;
        GlassOptionsPanel.IsHitTestVisible = enabled;
        BlurOpacityCombo.IsEnabled = enabled;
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

    private async void PopupTemplateCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_initializing || PopupTemplateCombo is null || PopupTemplateCombo.SelectedIndex < 0) return;
        string chosen = TemplateValues[Math.Clamp(PopupTemplateCombo.SelectedIndex, 0, TemplateValues.Length - 1)];
        await SaveAsync("popup_template", chosen);
    }

    private async void TranslucentToggle_Toggled(object sender, RoutedEventArgs e)
    {
        if (_initializing || TranslucentToggle is null) return;
        GlassExpander.IsExpanded = TranslucentToggle.IsOn;
        RefreshGlassAvailability();
        await SaveAsync("popup_translucent", TranslucentToggle.IsOn);
    }

    private async void BlurOpacityCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_initializing || BlurOpacityCombo is null || BlurOpacityCombo.SelectedIndex < 0) return;
        int chosen = BlurOpacityValues[Math.Clamp(BlurOpacityCombo.SelectedIndex, 0, BlurOpacityValues.Length - 1)];
        await SaveAsync("popup_blur_opacity", chosen);
    }

    private async void PositionCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_initializing || PositionCombo is null || PositionCombo.SelectedIndex < 0) return;
        string chosen = PositionValues[Math.Clamp(PositionCombo.SelectedIndex, 0, PositionValues.Length - 1)];
        if (chosen == "自定义" && _state.CustomAnchor is null)
        {
            await OpenLayoutEditorAndPollAsync();
            return;
        }
        await SaveAsync("position", chosen);
    }

    private async void CustomizeLayout_Click(object sender, RoutedEventArgs e)
    {
        await OpenLayoutEditorAndPollAsync();
    }

    private async Task OpenLayoutEditorAndPollAsync()
    {
        var window = MainWindow.CurrentWindow;
        if (window is null) return;
        _editorPoll?.Cancel();
        var cts = _editorPoll = new CancellationTokenSource();
        if (!await window.RunCommandAsync("open_layout_editor")) return;
        try
        {
            // Poll gently while the floating desktop editor is open so saving
            // reflects immediately back into the WinUI card summary.
            for (int i = 0; i < 600; i++)
            {
                await Task.Delay(350, cts.Token);
                if (cts.IsCancellationRequested) break;
                if (!await window.ReloadAsync()) break;
                if (!_state.LayoutEditorOpen) break;
            }
        }
        catch (TaskCanceledException) { }
    }

    private async void StackModeCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_initializing || StackModeCombo is null || StackModeCombo.SelectedIndex < 0) return;
        string chosen = StackModeValues[Math.Clamp(StackModeCombo.SelectedIndex, 0, StackModeValues.Length - 1)];
        await SaveAsync("stack_mode", chosen);
    }

    private async void EnterAnimationCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_initializing || EnterAnimationCombo is null || EnterAnimationCombo.SelectedIndex < 0) return;
        string chosen = AnimationValues[Math.Clamp(EnterAnimationCombo.SelectedIndex, 0, AnimationValues.Length - 1)];
        SlideDirectionCard.Visibility = chosen == "slide" ? Visibility.Visible : Visibility.Collapsed;
        await SaveAsync("enter_animation", chosen);
    }

    private async void SlideDirectionCombo_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_initializing || SlideDirectionCombo is null || SlideDirectionCombo.SelectedIndex < 0) return;
        string chosen = SlideDirectionValues[Math.Clamp(SlideDirectionCombo.SelectedIndex, 0, SlideDirectionValues.Length - 1)];
        await SaveAsync("slide_direction", chosen);
    }

    private async void PreviewPopups_Click(object sender, RoutedEventArgs e)
    {
        var window = MainWindow.CurrentWindow;
        if (window is null) return;
        PreviewPopupsButton.IsEnabled = false;
        try
        {
            await window.RunCommandAsync("preview_notifications");
            await Task.Delay(600);
        }
        finally
        {
            PreviewPopupsButton.IsEnabled = true;
        }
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
