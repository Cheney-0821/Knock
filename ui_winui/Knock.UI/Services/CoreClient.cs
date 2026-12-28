using System;
using System.Net;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Threading;
using System.Threading.Tasks;

namespace Knock.UI.Services;

// The Python host launches WinUI with this one-process-only endpoint + token.
// Do not store either value in settings.json or in diagnostic logs.
public sealed class CoreClient : IDisposable
{
    public static CoreClient Current { get; } = new();
    private readonly HttpClient? _http;
    private readonly string? _token;
    private readonly SemaphoreSlim _serialize = new(1, 1);
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web);

    public bool IsConfigured => _http is not null;

    private CoreClient()
    {
        var url = (Environment.GetEnvironmentVariable("KNOCK_UI_API") ?? Environment.GetEnvironmentVariable("MSGNOTIFIER_UI_API"));
        var token = (Environment.GetEnvironmentVariable("KNOCK_UI_TOKEN") ?? Environment.GetEnvironmentVariable("MSGNOTIFIER_UI_TOKEN"));
        if (string.IsNullOrWhiteSpace(url) || string.IsNullOrWhiteSpace(token)) return;
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri) ||
            uri.Scheme != "http" || uri.Host != "127.0.0.1" || uri.AbsolutePath != "/rpc") return;
        _token = token;
        _http = new HttpClient(new HttpClientHandler { UseProxy = false })
        {
            Timeout = TimeSpan.FromSeconds(6)
        };
    }

    public async Task<CoreSnapshot> ExecuteAsync(string action, object? parameters = null)
    {
        if (_http is null || _token is null)
            throw new InvalidOperationException(Loc.T("rpc.not_connected"));
        await _serialize.WaitAsync();
        try
        {
            var req = new System.Collections.Generic.Dictionary<string, object?>
            {
                ["action"] = action
            };
            if (parameters is not null)
            {
                using var p = JsonDocument.Parse(JsonSerializer.Serialize(parameters, JsonOptions));
                foreach (var item in p.RootElement.EnumerateObject()) req[item.Name] = item.Value.Clone();
            }
            using var request = new HttpRequestMessage(HttpMethod.Post,
                (Environment.GetEnvironmentVariable("KNOCK_UI_API") ?? Environment.GetEnvironmentVariable("MSGNOTIFIER_UI_API")));
            request.Headers.Add("X-Knock-Token", _token);
            request.Content = new StringContent(JsonSerializer.Serialize(req, JsonOptions),
                Encoding.UTF8, "application/json");
            using var response = await _http.SendAsync(request);
            var data = await response.Content.ReadAsStringAsync();
            var envelope = JsonSerializer.Deserialize<CoreEnvelope>(data, JsonOptions)
                ?? throw new InvalidOperationException(Loc.T("rpc.invalid_response"));
            if (!response.IsSuccessStatusCode || !envelope.Ok || envelope.Data is null)
                throw new InvalidOperationException(Loc.F("rpc.save_failed_fmt", DescribeRpcError(envelope.Error ?? response.StatusCode.ToString())));
            return envelope.Data;
        }
        catch (HttpRequestException ex) { throw new InvalidOperationException(Loc.T("rpc.connect_failed"), ex); }
        catch (TaskCanceledException ex) { throw new InvalidOperationException(Loc.T("rpc.timeout"), ex); }
        finally { _serialize.Release(); }
    }

    private static string DescribeRpcError(string code) => code switch
    {
        "shortcut_requires_process_selection" => Loc.T("rpc.err.shortcut_requires_process_selection"),
        "shortcut_not_resolved" => Loc.T("rpc.err.shortcut_not_resolved"),
        "select_shortcut_or_exe" => Loc.T("rpc.err.select_shortcut_or_exe"),
        "avatar_source_process_mismatch" => Loc.T("rpc.err.avatar_source_process_mismatch"),
        "avatar_source_missing_select_shortcut" => Loc.T("rpc.err.avatar_source_missing_select_shortcut"),
        "already_monitored" => Loc.T("rpc.err.already_monitored"),
        _ => code
    };

    public void Dispose() { _http?.Dispose(); _serialize.Dispose(); }
}

public sealed class CoreEnvelope
{
    [JsonPropertyName("ok")] public bool Ok { get; set; }
    [JsonPropertyName("error")] public string? Error { get; set; }
    [JsonPropertyName("data")] public CoreSnapshot? Data { get; set; }
}

public sealed class CoreSnapshot
{
    [JsonPropertyName("update")] public CoreUpdate Update { get; set; } = new();
    [JsonPropertyName("diagnostic_text")] public string? DiagnosticText { get; set; }
    [JsonPropertyName("diagnostic_bundle_path")] public string? DiagnosticBundlePath { get; set; }
    [JsonPropertyName("monitoring")] public bool Monitoring { get; set; }
    [JsonPropertyName("targets")] public System.Collections.Generic.List<CoreApp> Targets { get; set; } = new();
    [JsonPropertyName("position")] public string Position { get; set; } = "右上";
    [JsonPropertyName("popup_scale")] public double PopupScale { get; set; } = 1.0;
    [JsonPropertyName("custom_anchor")] public CoreCustomAnchor? CustomAnchor { get; set; }
    [JsonPropertyName("stack_mode")] public string StackMode { get; set; } = "list";
    [JsonPropertyName("enter_animation")] public string EnterAnimation { get; set; } = "pop";
    [JsonPropertyName("slide_direction")] public string SlideDirection { get; set; } = "auto";
    [JsonPropertyName("popup_template")] public string PopupTemplate { get; set; } = "macos";
    [JsonPropertyName("popup_translucent")] public bool PopupTranslucent { get; set; } = true;
    [JsonPropertyName("popup_blur_opacity")] public int PopupBlurOpacity { get; set; } = 30;
    [JsonPropertyName("banner_style")] public string BannerStyle { get; set; } = "auto";
    [JsonPropertyName("layout_editor_open")] public bool LayoutEditorOpen { get; set; }
    [JsonPropertyName("duration")] public int Duration { get; set; } = 5;
    [JsonPropertyName("pin_until_click")] public bool PinUntilClick { get; set; }
    [JsonPropertyName("dnd_enabled")] public bool DndEnabled { get; set; }
    [JsonPropertyName("dnd_start")] public string DndStart { get; set; } = "09:00";
    [JsonPropertyName("dnd_end")] public string DndEnd { get; set; } = "18:00";
    [JsonPropertyName("dnd_days")] public int[] DndDays { get; set; } = Array.Empty<int>();
    [JsonPropertyName("language")] public string Language { get; set; } = "auto";
    [JsonPropertyName("resolved_language")] public string ResolvedLanguage { get; set; } = "";
    [JsonPropertyName("running_apps")] public System.Collections.Generic.List<CoreRunningApp>? RunningApps { get; set; }
    [JsonPropertyName("resolved_candidate")] public CoreResolvedCandidate? ResolvedCandidate { get; set; }
    [JsonPropertyName("changelog")] public System.Collections.Generic.List<CoreChangelogEntry>? Changelog { get; set; }
    [JsonPropertyName("whats_new")] public CoreWhatsNew? WhatsNew { get; set; }
    [JsonPropertyName("active_notice")] public CoreNotice? ActiveNotice { get; set; }
    [JsonPropertyName("feedback_history")] public System.Collections.Generic.List<CoreFeedbackItem>? FeedbackHistory { get; set; }
    [JsonPropertyName("feedback_refreshing")] public bool FeedbackRefreshing { get; set; }
}

public sealed class CoreChangelogSection
{
    [JsonPropertyName("heading")] public string Heading { get; set; } = "";
    [JsonPropertyName("items")] public System.Collections.Generic.List<string> Items { get; set; } = new();
}

public sealed class CoreChangelogEntry
{
    [JsonPropertyName("version")] public string Version { get; set; } = "";
    [JsonPropertyName("date")] public string Date { get; set; } = "";
    [JsonPropertyName("sections")] public System.Collections.Generic.List<CoreChangelogSection> Sections { get; set; } = new();
}

public sealed class CoreFeedbackItem
{
    [JsonPropertyName("feedback_id")] public string FeedbackId { get; set; } = "";
    [JsonPropertyName("submitted_at")] public string SubmittedAt { get; set; } = "";
    [JsonPropertyName("version")] public string Version { get; set; } = "";
    [JsonPropertyName("summary")] public string Summary { get; set; } = "";
    [JsonPropertyName("status")] public string Status { get; set; } = "received";
    [JsonPropertyName("fixed_in_version")] public string? FixedInVersion { get; set; }
    [JsonPropertyName("reply")] public string Reply { get; set; } = "";
    [JsonPropertyName("updated_at")] public string? UpdatedAt { get; set; }
    [JsonPropertyName("resolved_notified")] public bool ResolvedNotified { get; set; }
    [JsonPropertyName("resolved_for_current")] public bool ResolvedForCurrent { get; set; }
}

public sealed class CoreWhatsNew
{
    [JsonPropertyName("version")] public string Version { get; set; } = "";
    [JsonPropertyName("date")] public string Date { get; set; } = "";
    [JsonPropertyName("sections")] public System.Collections.Generic.List<CoreChangelogSection> Sections { get; set; } = new();
    [JsonPropertyName("resolved_feedback")] public System.Collections.Generic.List<CoreFeedbackItem> ResolvedFeedback { get; set; } = new();
}

public sealed class CoreNotice
{
    [JsonPropertyName("id")] public string Id { get; set; } = "";
    [JsonPropertyName("title")] public string Title { get; set; } = "";
    [JsonPropertyName("body")] public string Body { get; set; } = "";
    [JsonPropertyName("level")] public string Level { get; set; } = "info";
    [JsonPropertyName("url")] public string Url { get; set; } = "";
}

public sealed class CoreCustomAnchor
{
    [JsonPropertyName("monitor")] public string Monitor { get; set; } = "";
    [JsonPropertyName("rel_x")] public double RelX { get; set; }
    [JsonPropertyName("rel_y")] public double RelY { get; set; }
}

public sealed class CoreRunningApp
{
    [JsonPropertyName("display_name")] public string DisplayName { get; set; } = "";
    [JsonPropertyName("process_name")] public string ProcessName { get; set; } = "";
    [JsonPropertyName("executable_path")] public string ExecutablePath { get; set; } = "";
    [JsonPropertyName("has_audio_session")] public bool HasAudioSession { get; set; }
    [JsonPropertyName("already_monitored")] public bool AlreadyMonitored { get; set; }
}

public sealed class CoreResolvedCandidate
{
    [JsonPropertyName("display_name")] public string DisplayName { get; set; } = "";
    [JsonPropertyName("process_name")] public string ProcessName { get; set; } = "";
    [JsonPropertyName("executable_path")] public string ExecutablePath { get; set; } = "";
    [JsonPropertyName("source_path")] public string SourcePath { get; set; } = "";
    [JsonPropertyName("icon_location")] public string IconLocation { get; set; } = "";
    [JsonPropertyName("resolution")] public string Resolution { get; set; } = "direct";
}

public sealed class CoreApp
{
    [JsonPropertyName("display_name")] public string DisplayName { get; set; } = "";
    [JsonPropertyName("process_name")] public string ProcessName { get; set; } = "";
    [JsonPropertyName("enabled")] public bool Enabled { get; set; }
    [JsonPropertyName("icon_path")] public string? IconPath { get; set; }
    [JsonPropertyName("icon_char")] public string? IconChar { get; set; }
    [JsonPropertyName("icon_color")] public string? IconColor { get; set; }
    [JsonPropertyName("status")] public string Status { get; set; } = "not_running";
    [JsonPropertyName("resolution")] public string Resolution { get; set; } = "direct";
}

public sealed class CoreUpdate
{
    [JsonPropertyName("auto_download_updates")] public bool AutoDownloadUpdates { get; set; } = true;
    [JsonPropertyName("current_version")] public string CurrentVersion { get; set; } = "";
    [JsonPropertyName("last_check_result")] public string LastCheckResult { get; set; } = "never_checked";
    [JsonPropertyName("latest_version")] public string? LatestVersion { get; set; }
    [JsonPropertyName("last_check_at")] public string? LastCheckAt { get; set; }
    [JsonPropertyName("error")] public string? Error { get; set; }
    [JsonPropertyName("download_status")] public string DownloadStatus { get; set; } = "idle";
    [JsonPropertyName("downloaded_bytes")] public long DownloadedBytes { get; set; }
    [JsonPropertyName("download_total_bytes")] public long DownloadTotalBytes { get; set; }
    [JsonPropertyName("download_error")] public string? DownloadError { get; set; }
    [JsonPropertyName("ready_to_install")] public bool ReadyToInstall { get; set; }
    [JsonPropertyName("can_install")] public bool CanInstall { get; set; }
}
