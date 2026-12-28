using System;
using System.Collections.ObjectModel;
using System.Linq;
using Knock.UI.Models;
using Knock.UI.Services;

namespace Knock.UI.State;

// The Python monitoring process is the single source of truth.
public sealed class PrototypeState
{
    public static PrototypeState Current { get; } = new();
    public ObservableCollection<MonitoredApp> Apps { get; } = new();
    public bool IsHydrating { get; private set; }
    public CoreUpdate Update { get; private set; } = new();
    public bool Monitoring { get; private set; }
    public string Position { get; private set; } = "右上";
    public double PopupScale { get; private set; } = 1.0;
    public CoreCustomAnchor? CustomAnchor { get; private set; }
    public string StackMode { get; private set; } = "list";
    public string EnterAnimation { get; private set; } = "pop";
    public string SlideDirection { get; private set; } = "auto";
    public string PopupTemplate { get; private set; } = "macos";
    public bool PopupTranslucent { get; private set; } = true;
    public int PopupBlurOpacity { get; private set; } = 30;
    public string BannerStyle { get; private set; } = "auto";
    public bool LayoutEditorOpen { get; private set; }
    public int DurationSeconds { get; private set; } = 5;
    public bool PinUntilClick { get; private set; }
    public int ThemeSelection { get; set; }
    public string LanguagePreference { get; private set; } = "auto";
    public string ResolvedLanguage { get; private set; } = Loc.CurrentLanguage;
    public bool QuietEnabled { get; private set; }
    public TimeSpan QuietStart { get; private set; } = new(9, 0, 0);
    public TimeSpan QuietEnd { get; private set; } = new(18, 0, 0);
    public bool[] QuietDays { get; } = new bool[7];
    public CoreWhatsNew? WhatsNew { get; private set; }
    public CoreNotice? ActiveNotice { get; private set; }
    public System.Collections.Generic.List<CoreFeedbackItem> FeedbackHistory { get; private set; } = new();
    public bool FeedbackRefreshing { get; private set; }

    public void Apply(CoreSnapshot snapshot)
    {
        IsHydrating = true;
        try
        {
            Update = snapshot.Update ?? new CoreUpdate();
            LanguagePreference = string.IsNullOrWhiteSpace(snapshot.Language) ? "auto" : snapshot.Language;
            var targetLang = string.IsNullOrWhiteSpace(snapshot.ResolvedLanguage)
                ? LanguagePreference : snapshot.ResolvedLanguage;
            var langChanged = Loc.SetLanguage(targetLang);
            ResolvedLanguage = Loc.CurrentLanguage;
            Monitoring = snapshot.Monitoring;
            Position = snapshot.Position switch
            {
                "左上" or "顶部" or "右上" or "左下" or "底部" or "右下" or "自定义" => snapshot.Position,
                _ => "右上"
            };
            PopupScale = Math.Clamp(snapshot.PopupScale <= 0 ? 1.0 : snapshot.PopupScale, 0.75, 1.35);
            CustomAnchor = snapshot.CustomAnchor;
            StackMode = snapshot.StackMode is "stack" ? "stack" : "list";
            EnterAnimation = snapshot.EnterAnimation is "slide" or "fade" ? snapshot.EnterAnimation : "pop";
            SlideDirection = snapshot.SlideDirection is "top" or "bottom" or "left" or "right"
                ? snapshot.SlideDirection : "auto";
            PopupTemplate = snapshot.PopupTemplate is "win11" ? "win11" : "macos";
            PopupTranslucent = snapshot.PopupTranslucent;
            PopupBlurOpacity = snapshot.PopupBlurOpacity switch
            {
                <= 15 => 0,
                >= 45 => 60,
                _ => 30
            };
            BannerStyle = snapshot.BannerStyle is "light" or "dark" ? snapshot.BannerStyle : "auto";
            ThemeSelection = BannerStyle switch
            {
                "light" => 1,
                "dark" => 2,
                _ => 0
            };
            LayoutEditorOpen = snapshot.LayoutEditorOpen;
            DurationSeconds = Math.Clamp(snapshot.Duration, 1, 10);
            PinUntilClick = snapshot.PinUntilClick;
            QuietEnabled = snapshot.DndEnabled;
            QuietStart = ParseTime(snapshot.DndStart, new TimeSpan(9, 0, 0));
            QuietEnd = ParseTime(snapshot.DndEnd, new TimeSpan(18, 0, 0));
            for (int i = 0; i < QuietDays.Length; i++)
                QuietDays[i] = snapshot.DndDays.Contains(i);
            WhatsNew = snapshot.WhatsNew;
            ActiveNotice = snapshot.ActiveNotice;
            FeedbackHistory = snapshot.FeedbackHistory ?? new System.Collections.Generic.List<CoreFeedbackItem>();
            FeedbackRefreshing = snapshot.FeedbackRefreshing;

            // Keep row objects stable during periodic status checks (every 6 seconds).
            // Rebuild only when apps or their immutable avatar metadata changed.
            bool sameRows = Apps.Count == snapshot.Targets.Count;
            if (sameRows)
            {
                for (int i = 0; i < Apps.Count; i++)
                {
                    var old = Apps[i];
                    var incoming = snapshot.Targets[i];
                    if (old.DisplayName != incoming.DisplayName ||
                        old.ProcessName != incoming.ProcessName ||
                        old.IconPath != incoming.IconPath ||
                        old.IconChar != (incoming.IconChar ?? "") ||
                        old.IconColor != (incoming.IconColor ?? "#636366") ||
                        old.Resolution != incoming.Resolution)
                    {
                        sameRows = false;
                        break;
                    }
                }
            }
            if (!sameRows)
            {
                Apps.Clear();
                foreach (var app in snapshot.Targets)
                    Apps.Add(new MonitoredApp(app.DisplayName, app.ProcessName, null, app.Enabled,
                                              app.IconPath, app.IconChar, app.IconColor, app.Status, app.Resolution));
            }
            else
            {
                for (int i = 0; i < Apps.Count; i++)
                {
                    Apps[i].ApplyRuntimeStatus(snapshot.Targets[i].Enabled, snapshot.Targets[i].Status);
                    if (langChanged) Apps[i].RefreshLocalization();
                }
            }
        }
        finally { IsHydrating = false; }
    }

    private static TimeSpan ParseTime(string value, TimeSpan fallback) =>
        TimeSpan.TryParseExact(value, @"hh\:mm", null, out var time) ? time : fallback;
}
