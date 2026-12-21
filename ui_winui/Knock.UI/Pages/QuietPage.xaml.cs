using System;
using System.Collections.Generic;
using System.Linq;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Knock.UI.Services;
using Knock.UI.State;

namespace Knock.UI.Pages;

public sealed partial class QuietPage : Page, IBackendRefreshable
{
    private readonly PrototypeState _state = PrototypeState.Current;
    private bool _initializing = true;

    public QuietPage()
    {
        InitializeComponent();
        RefreshFromState();
    }

    public void RefreshFromState()
    {
        _initializing = true;
        ApplyLocalization();
        QuietEnabled.IsOn = _state.QuietEnabled;
        StartTime.Time = _state.QuietStart;
        EndTime.Time = _state.QuietEnd;
        CheckBox[] days = [Day0, Day1, Day2, Day3, Day4, Day5, Day6];
        for (int i = 0; i < 7; i++) days[i].IsChecked = _state.QuietDays[i];
        RefreshScheduleAvailability();
        _initializing = false;
    }

    private void ApplyLocalization()
    {
        PageTitleText.Text = Loc.T("quiet.title");
        PageSubtitleText.Text = Loc.T("quiet.subtitle");
        QuietHeaderText.Text = Loc.T("quiet.toggle_header");
        QuietDescText.Text = Loc.T("quiet.toggle_desc");
        QuietEnabled.OnContent = Loc.T("common.on");
        QuietEnabled.OffContent = Loc.T("common.off");
        ScheduleSectionHeader.Text = Loc.T("quiet.schedule_header");
        StartTimeLabel.Text = Loc.T("quiet.start_time");
        EndTimeLabel.Text = Loc.T("quiet.end_time");
        RepeatDaysLabel.Text = Loc.T("quiet.repeat_days");
        CheckBox[] days = [Day0, Day1, Day2, Day3, Day4, Day5, Day6];
        for (int i = 0; i < 7; i++) days[i].Content = Loc.T($"quiet.day_{i}");
    }

    private void RefreshScheduleAvailability()
    {
        SchedulePanel.IsHitTestVisible = QuietEnabled.IsOn;
        // Keep explanatory text fully readable; dim input elements only.
        StartTime.IsEnabled = QuietEnabled.IsOn;
        EndTime.IsEnabled = QuietEnabled.IsOn;
        CheckBox[] days = [Day0, Day1, Day2, Day3, Day4, Day5, Day6];
        foreach (var day in days) day.IsEnabled = QuietEnabled.IsOn;
        ScheduleStatus.Text = QuietEnabled.IsOn
            ? Loc.T("quiet.status_enabled")
            : Loc.T("quiet.status_disabled");
    }

    private async void QuietEnabled_Toggled(object sender, RoutedEventArgs e)
    {
        if (_initializing || QuietEnabled is null) return;
        if (QuietEnabled.IsOn) QuietExpander.IsExpanded = true;
        RefreshScheduleAvailability();
        await SaveAsync("dnd_enabled", QuietEnabled.IsOn);
    }

    private async void ScheduleTimeChanged(object sender, TimePickerValueChangedEventArgs e)
    {
        if (_initializing || StartTime is null || EndTime is null) return;
        await MainWindow.CurrentWindow!.RunCommandAsync("patch_settings", new
        {
            values = new Dictionary<string, object>
            {
                ["dnd_start"] = StartTime.Time.ToString(@"hh\:mm"),
                ["dnd_end"] = EndTime.Time.ToString(@"hh\:mm")
            }
        });
    }

    private async void WeekdayChanged(object sender, RoutedEventArgs e)
    {
        if (_initializing) return;
        CheckBox[] days = [Day0, Day1, Day2, Day3, Day4, Day5, Day6];
        int[] selected = Enumerable.Range(0, 7).Where(i => days[i].IsChecked == true).ToArray();
        await SaveAsync("dnd_days", selected);
    }

    private System.Threading.Tasks.Task<bool> SaveAsync(string key, object value) =>
        MainWindow.CurrentWindow!.RunCommandAsync("patch_settings",
            new { values = new Dictionary<string, object> { [key] = value } });
}
