using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text.Json;

namespace Knock.UI.Services;

/// <summary>
/// Loads shared JSON locale files (locales/zh-CN.json, locales/en-US.json, ...).
/// </summary>
public static class Loc
{
    private const string DefaultFallback = "en-US";
    private static readonly Dictionary<string, Dictionary<string, string>> Cache = new(StringComparer.OrdinalIgnoreCase);

    public static string CurrentLanguage { get; private set; } = DetectSystemLanguage();

    public static string DetectSystemLanguage()
    {
        try
        {
            var ui = CultureInfo.CurrentUICulture;
            if (ui.TwoLetterISOLanguageName.Equals("zh", StringComparison.OrdinalIgnoreCase))
                return "zh-CN";
        }
        catch { }
        return DefaultFallback;
    }

    public static bool SetLanguage(string? language)
    {
        var next = string.IsNullOrWhiteSpace(language) || language.Equals("auto", StringComparison.OrdinalIgnoreCase)
            ? DetectSystemLanguage()
            : language.Trim();
        if (string.Equals(CurrentLanguage, next, StringComparison.OrdinalIgnoreCase))
            return false;
        CurrentLanguage = next;
        return true;
    }

    public static string T(string key)
    {
        var catalog = LoadCatalog(CurrentLanguage);
        if (catalog.TryGetValue(key, out var value))
            return value;
        if (!CurrentLanguage.Equals(DefaultFallback, StringComparison.OrdinalIgnoreCase))
        {
            var fallback = LoadCatalog(DefaultFallback);
            if (fallback.TryGetValue(key, out var fbValue))
                return fbValue;
        }
        return key;
    }

    public static string F(string key, params object[] args)
    {
        var template = T(key);
        try
        {
            return string.Format(CultureInfo.CurrentCulture, template, args);
        }
        catch
        {
            return template;
        }
    }

    private static Dictionary<string, string> LoadCatalog(string lang)
    {
        if (Cache.TryGetValue(lang, out var existing))
            return existing;

        var data = new Dictionary<string, string>(StringComparer.Ordinal);
        var path = ResolveLocaleFile(lang);
        if (path is not null)
        {
            try
            {
                var json = File.ReadAllText(path);
                var parsed = JsonSerializer.Deserialize<Dictionary<string, string>>(json);
                if (parsed is not null) data = parsed;
            }
            catch { }
        }
        Cache[lang] = data;
        return data;
    }

    private static string? ResolveLocaleFile(string lang)
    {
        var fileName = $"{lang}.json";
        var direct = Path.Combine(AppContext.BaseDirectory, "locales", fileName);
        if (File.Exists(direct)) return direct;

        // Walk up a few parent directories for unpackaged dev runs.
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        for (int i = 0; i < 6 && dir is not null; i++, dir = dir.Parent)
        {
            var candidate = Path.Combine(dir.FullName, "locales", fileName);
            if (File.Exists(candidate)) return candidate;
        }
        return null;
    }
}
