using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using Avalonia.Platform;
using Avalonia.Rendering.SceneGraph;
using Avalonia.Skia;
using SkiaSharp;

namespace Epubmaxxing.Controls;

/// <summary>
/// Animated "liquid" background drawn by an SkSL runtime shader (water
/// surface with light reflections and caustics). Colors come from
/// Palette.axaml. If the shader fails to compile or draw, the control fills
/// with <see cref="DeepColor"/> instead of breaking the window.
/// </summary>
public sealed class ShaderBackground : Control
{
    public static readonly StyledProperty<Color> DeepColorProperty =
        AvaloniaProperty.Register<ShaderBackground, Color>(nameof(DeepColor), Colors.Black);

    public static readonly StyledProperty<Color> ShallowColorProperty =
        AvaloniaProperty.Register<ShaderBackground, Color>(nameof(ShallowColor));

    public static readonly StyledProperty<Color> HighlightColorProperty =
        AvaloniaProperty.Register<ShaderBackground, Color>(nameof(HighlightColor));

    /// <summary>Strength of reflections and caustics (shader uniform <c>intensity</c>).</summary>
    public static readonly StyledProperty<double> IntensityProperty =
        AvaloniaProperty.Register<ShaderBackground, double>(nameof(Intensity), 1.0);

    /// <summary>Wave size: higher values give more, smaller waves (shader uniform <c>scale</c>).</summary>
    public static readonly StyledProperty<double> ScaleProperty =
        AvaloniaProperty.Register<ShaderBackground, double>(nameof(Scale), 1.0);

    /// <summary>
    /// Animate the surface. Off by default: a still frame is drawn only when the
    /// window repaints, while animating costs CPU/GPU on every frame.
    /// </summary>
    public static readonly StyledProperty<bool> IsAnimatedProperty =
        AvaloniaProperty.Register<ShaderBackground, bool>(nameof(IsAnimated), false);

    /// <summary>Redraw interval while animating; the motion is slow, so 30 fps is plenty.</summary>
    private static readonly TimeSpan FrameInterval = TimeSpan.FromMilliseconds(33);

    private static readonly SKRuntimeEffect? RuntimeEffect = CompileEffect();

    private static bool _drawFailureLogged;

    private readonly Stopwatch _clock = Stopwatch.StartNew();
    private TimeSpan _lastFrame;
    private bool _frameRequested;

    static ShaderBackground()
    {
        AffectsRender<ShaderBackground>(
            DeepColorProperty, ShallowColorProperty, HighlightColorProperty,
            IntensityProperty, ScaleProperty, IsAnimatedProperty);
        IsHitTestVisibleProperty.OverrideDefaultValue<ShaderBackground>(false);
    }

    public Color DeepColor
    {
        get => GetValue(DeepColorProperty);
        set => SetValue(DeepColorProperty, value);
    }

    public Color ShallowColor
    {
        get => GetValue(ShallowColorProperty);
        set => SetValue(ShallowColorProperty, value);
    }

    public Color HighlightColor
    {
        get => GetValue(HighlightColorProperty);
        set => SetValue(HighlightColorProperty, value);
    }

    public double Intensity
    {
        get => GetValue(IntensityProperty);
        set => SetValue(IntensityProperty, value);
    }

    public double Scale
    {
        get => GetValue(ScaleProperty);
        set => SetValue(ScaleProperty, value);
    }

    public bool IsAnimated
    {
        get => GetValue(IsAnimatedProperty);
        set => SetValue(IsAnimatedProperty, value);
    }

    public override void Render(DrawingContext context)
    {
        var time = IsAnimated ? (float)_clock.Elapsed.TotalSeconds : 0f;
        var size = Bounds.Size;
        var frame = new ShaderFrame(
            DeepColor,
            new Dictionary<string, float[]>
            {
                ["iResolution"] = [(float)size.Width, (float)size.Height],
                ["iTime"] = [time],
                ["intensity"] = [(float)Intensity],
                ["scale"] = [(float)Scale],
                ["deepColor"] = Rgb(DeepColor),
                ["shallowColor"] = Rgb(ShallowColor),
                ["highlightColor"] = Rgb(HighlightColor),
            });
        context.Custom(new DrawOperation(new Rect(size), frame));

        if (IsAnimated)
        {
            RequestNextFrame();
        }
    }

    private void RequestNextFrame()
    {
        if (_frameRequested || TopLevel.GetTopLevel(this) is not { } topLevel)
        {
            return;
        }

        _frameRequested = true;
        topLevel.RequestAnimationFrame(_ =>
        {
            _frameRequested = false;
            var now = _clock.Elapsed;
            if (now - _lastFrame >= FrameInterval)
            {
                _lastFrame = now;
                InvalidateVisual();
            }
            else
            {
                RequestNextFrame();
            }
        });
    }

    private static SKRuntimeEffect? CompileEffect()
    {
        var effect = SKRuntimeEffect.CreateShader(ShaderSource, out var errors);
        if (effect is null)
        {
            Trace.TraceWarning($"ShaderBackground: shader compilation failed: {errors}");
        }
        return effect;
    }

    private static float[] Rgb(Color color) => [color.R / 255f, color.G / 255f, color.B / 255f];

    /// <summary>Uniform values by name; the shader may declare any subset of them.</summary>
    private sealed record ShaderFrame(Color FallbackColor, IReadOnlyDictionary<string, float[]> Uniforms);

    private sealed class DrawOperation(Rect bounds, ShaderFrame frame) : ICustomDrawOperation
    {
        public Rect Bounds => bounds;

        public bool HitTest(Point _) => false;

        public bool Equals(ICustomDrawOperation? _) => false;

        public void Dispose()
        {
        }

        public void Render(ImmediateDrawingContext context)
        {
            if (context.TryGetFeature<ISkiaSharpApiLeaseFeature>() is not { } leaseFeature)
            {
                return;
            }

            using var lease = leaseFeature.Lease();
            var canvas = lease.SkCanvas;
            var rect = SKRect.Create((float)bounds.Width, (float)bounds.Height);

            // This runs on the render thread: an exception here would leave the
            // whole window blank, so any shader problem falls back to a flat fill.
            try
            {
                if (RuntimeEffect is not null)
                {
                    DrawShader(canvas, rect, RuntimeEffect);
                    return;
                }
            }
            catch (Exception error)
            {
                LogDrawFailureOnce(error);
            }

            using var fallback = new SKPaint { Color = ToSkColor(frame.FallbackColor) };
            canvas.DrawRect(rect, fallback);
        }

        private void DrawShader(SKCanvas canvas, SKRect rect, SKRuntimeEffect effect)
        {
            var uniforms = new SKRuntimeEffectUniforms(effect);
            foreach (var name in effect.Uniforms.Where(frame.Uniforms.ContainsKey))
            {
                var value = frame.Uniforms[name];
                // A scalar uniform (float) only accepts a float, not a one-element array.
                uniforms[name] = value.Length == 1 ? value[0] : value;
            }

            using var shader = effect.ToShader(uniforms);
            using var paint = new SKPaint { Shader = shader };
            canvas.DrawRect(rect, paint);
        }

        private static void LogDrawFailureOnce(Exception error)
        {
            if (!_drawFailureLogged)
            {
                _drawFailureLogged = true;
                Trace.TraceWarning($"ShaderBackground: drawing failed, using a flat fill: {error}");
            }
        }

        private static SKColor ToSkColor(Color color) => new(color.R, color.G, color.B, color.A);
    }

    // Water surface: a sum of sine waves (with domain warping) gives a height
    // field; its normal drives diffuse, specular and Fresnel lighting, and a
    // refracted lookup adds caustics. Uniform names must match the dictionary
    // in Render(); undeclared ones are simply skipped.
    private const string ShaderSource = """
        uniform float2 iResolution;
        uniform float iTime;

        uniform float intensity;
        uniform float scale;

        uniform float3 deepColor;
        uniform float3 shallowColor;
        uniform float3 highlightColor;

        // Organic wave height field
        float wave(float2 p, float t) {

            // Smooth domain warping
            p += 0.18 * float2(
                sin(p.y * 2.1 + t * 0.21),
                cos(p.x * 1.7 - t * 0.17)
            );

            return
                0.42 * sin(
                    dot(p, float2(2.4, 1.2))
                    + t * 0.65
                )
                + 0.25 * sin(
                    dot(p, float2(-1.7, 3.1))
                    - t * 0.43
                )
                + 0.16 * sin(
                    dot(p, float2(4.3, -2.8))
                    + t * 0.31
                )
                + 0.08 * sin(
                    dot(p, float2(7.2, 4.1))
                    - t * 0.54
                );
        }

        float3 surfaceNormal(float2 p, float t) {
            float e = 0.012;

            float h = wave(p, t);

            float dx = (
                h - wave(p + float2(e, 0.0), t)
            ) / e;

            float dy = (
                h - wave(p + float2(0.0, e), t)
            ) / e;

            return normalize(
                float3(dx * 0.34, dy * 0.34, 1.0)
            );
        }

        float caustics(float2 p, float t) {

            float a = sin(
                p.x * 3.1
                + sin(p.y * 2.7 + t * 0.15) * 1.4
            );

            float b = sin(
                p.y * 3.4
                + cos(p.x * 2.1 - t * 0.12) * 1.5
            );

            return pow(
                clamp(1.0 - abs(a * b), 0.0, 1.0),
                12.0
            );
        }

        half4 main(float2 fragCoord) {

            float2 uv = fragCoord / iResolution;

            float aspect =
                iResolution.x / iResolution.y;

            float2 p = (uv - 0.5)
                * float2(aspect, 1.0)
                * 5.0 * scale;

            p.y += 0.18 * p.x;

            // Slow ambient motion
            float t = iTime * 0.4;

            float h = wave(p, t);

            float3 normal = surfaceNormal(p, t);

            float3 light = normalize(
                float3(-0.5, -0.65, 1.0)
            );

            float3 view = normalize(
                float3(0.1, -0.2, 1.0)
            );

            // Diffuse lighting
            float diffuse = max(
                dot(normal, light), 0.0
            );

            // Blinn-Phong specular reflection
            float3 halfway = normalize(light + view);

            float specular = pow(
                max(dot(normal, halfway), 0.0),
                36.0
            );

            // Approximate Fresnel reflection
            float fresnel = pow(
                1.0 - max(dot(normal, view), 0.0),
                3.0
            );

            // Refraction-inspired distortion
            float2 q = p + normal.xy * 0.9;

            float caustic = caustics(q, t);

            // Water body
            float3 color = mix(
                deepColor,
                shallowColor,
                clamp(
                    diffuse * 0.55 + h * 0.13 + 0.15,
                    0.0,
                    1.0
                )
            );

            // Surface reflections
            color += highlightColor
                * specular * 0.45 * intensity;

            // Underwater light patterns
            color += highlightColor
                * caustic * 0.11 * intensity;

            // Fresnel highlights
            color += highlightColor
                * fresnel * 0.2;

            // Subtle vignette
            float2 center = uv - 0.5;

            color *= 1.0 - 0.5 * dot(center, center);

            return half4(
                half3(clamp(color, 0.0, 1.0)),
                1.0
            );
        }
        """;
}
