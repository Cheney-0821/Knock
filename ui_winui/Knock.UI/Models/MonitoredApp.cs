using System;
using System.ComponentModel;
using System.IO;
using System.Runtime.CompilerServices;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Knock.UI.Services;
using Windows.UI;
namespace Knock.UI.Models;
public sealed class MonitoredApp : INotifyPropertyChanged
{
    public string DisplayName { get; }
    public string ProcessName { get; }
    public string? ExecutablePath { get; }
    public string? IconPath { get; }
    public string IconChar { get; }
    public string IconColor { get; }
    public string Resolution { get; }
    public string AvatarLetter => !string.IsNullOrWhiteSpace(IconChar) ? IconChar : (DisplayName.Length > 0 ? DisplayName[..1] : "?");
    public ImageSource? AvatarImage { get; }
    public Visibility AvatarImageVisibility => AvatarImage is null ? Visibility.Collapsed : Visibility.Visible;
    public Visibility LetterVisibility => AvatarImage is null ? Visibility.Visible : Visibility.Collapsed;
    public Brush AvatarBrush { get; }
    private string _rawStatus;
    public string StatusText { get; private set; }
    public string EditTooltipText => Loc.T("overview.edit_avatar_tooltip");
    public string MoreTooltipText => Loc.T("overview.more_tooltip");
    public string EditButtonText => Loc.T("overview.btn_edit");
    public string RemoveButtonText => Loc.T("overview.btn_remove");
    public string ToggleOnText => Loc.T("common.on");
    public string ToggleOffText => Loc.T("common.off");
    private bool _isEnabled;
    public bool IsEnabled
    {
        get => _isEnabled;
        set { if (_isEnabled == value) return; _isEnabled = value; OnPropertyChanged(); }
    }
    public MonitoredApp(string displayName, string processName, string? path = null,
                        bool enabled = true, string? iconPath = null,
                        string? iconChar = null, string? iconColor = null,
                        string status = "not_running", string resolution = "direct")
    {
        DisplayName = displayName; ProcessName = processName; ExecutablePath = path;
        IconPath = iconPath;
        IconChar = iconChar ?? ""; IconColor = iconColor ?? "#636366"; Resolution = resolution;
        _isEnabled = enabled;
        _rawStatus = status;
        StatusText = BuildStatusText(status, resolution);
        try
        {
            var value = IconColor.TrimStart('#');
            if (value.Length != 6) throw new FormatException();
            AvatarBrush = new SolidColorBrush(Color.FromArgb(255,
                Convert.ToByte(value[..2], 16), Convert.ToByte(value.Substring(2, 2), 16),
                Convert.ToByte(value.Substring(4, 2), 16)));
        }
        catch { AvatarBrush = new SolidColorBrush(Color.FromArgb(255, 99, 99, 102)); }
        if (iconPath is not null && File.Exists(iconPath))
        {
            try { AvatarImage = new BitmapImage(new Uri(Path.GetFullPath(iconPath))); }
            catch { AvatarImage = null; }
        }
    }
    // Polling must change only the status of existing rows, not replace the full list.
    public void ApplyRuntimeStatus(bool enabled, string status)
    {
        IsEnabled = enabled;
        _rawStatus = status;
        var next = BuildStatusText(status, Resolution);
        if (StatusText == next) return;
        StatusText = next;
        OnPropertyChanged(nameof(StatusText));
    }

    public void RefreshLocalization()
    {
        StatusText = BuildStatusText(_rawStatus, Resolution);
        OnPropertyChanged(nameof(StatusText));
        OnPropertyChanged(nameof(EditTooltipText));
        OnPropertyChanged(nameof(MoreTooltipText));
        OnPropertyChanged(nameof(EditButtonText));
        OnPropertyChanged(nameof(RemoveButtonText));
        OnPropertyChanged(nameof(ToggleOnText));
        OnPropertyChanged(nameof(ToggleOffText));
    }

    private static string BuildStatusText(string status, string resolution)
    {
        var text = status switch
        {
            "paused" => Loc.T("overview.row_status_paused"),
            "audio_session" => Loc.T("overview.row_status_audio_session"),
            "running" => Loc.T("overview.row_status_running"),
            _ => Loc.T("overview.row_status_not_running")
        };
        if (resolution == "known_launcher" && (status is "not_running" or "running"))
            text += Loc.T("overview.row_status_confirm_process");
        return text;
    }

    public event PropertyChangedEventHandler? PropertyChanged;
    private void OnPropertyChanged([CallerMemberName] string? name = null) =>
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(name));
}
