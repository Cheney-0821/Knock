using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Markup;

namespace Knock.UI.Controls;

[ContentProperty(Name = nameof(CardContent))]
public sealed partial class LocalSettingsCard : UserControl
{
    public static readonly DependencyProperty HeaderProperty =
        DependencyProperty.Register(nameof(Header), typeof(string), typeof(LocalSettingsCard),
            new PropertyMetadata(string.Empty));

    public static readonly DependencyProperty DescriptionProperty =
        DependencyProperty.Register(nameof(Description), typeof(string), typeof(LocalSettingsCard),
            new PropertyMetadata(string.Empty, OnDescriptionChanged));

    public static readonly DependencyProperty HeaderIconGlyphProperty =
        DependencyProperty.Register(nameof(HeaderIconGlyph), typeof(string), typeof(LocalSettingsCard),
            new PropertyMetadata(string.Empty, OnHeaderIconGlyphChanged));

    public static readonly DependencyProperty CardContentProperty =
        DependencyProperty.Register(nameof(CardContent), typeof(object), typeof(LocalSettingsCard),
            new PropertyMetadata(null));

    public string Header
    {
        get => (string)GetValue(HeaderProperty);
        set => SetValue(HeaderProperty, value);
    }

    public string Description
    {
        get => (string)GetValue(DescriptionProperty);
        set => SetValue(DescriptionProperty, value);
    }

    public string HeaderIconGlyph
    {
        get => (string)GetValue(HeaderIconGlyphProperty);
        set => SetValue(HeaderIconGlyphProperty, value);
    }

    public object? CardContent
    {
        get => GetValue(CardContentProperty);
        set => SetValue(CardContentProperty, value);
    }

    public LocalSettingsCard()
    {
        InitializeComponent();
        UpdateDescriptionVisibility();
        UpdateHeaderIconVisibility();
    }

    private static void OnDescriptionChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        if (d is LocalSettingsCard card) card.UpdateDescriptionVisibility();
    }

    private static void OnHeaderIconGlyphChanged(DependencyObject d, DependencyPropertyChangedEventArgs e)
    {
        if (d is LocalSettingsCard card) card.UpdateHeaderIconVisibility();
    }

    private void UpdateDescriptionVisibility()
    {
        if (DescriptionBlock is not null)
            DescriptionBlock.Visibility = string.IsNullOrWhiteSpace(Description)
                ? Visibility.Collapsed
                : Visibility.Visible;
    }

    private void UpdateHeaderIconVisibility()
    {
        if (HeaderIconBlock is not null)
            HeaderIconBlock.Visibility = string.IsNullOrWhiteSpace(HeaderIconGlyph)
                ? Visibility.Collapsed
                : Visibility.Visible;
    }
}
