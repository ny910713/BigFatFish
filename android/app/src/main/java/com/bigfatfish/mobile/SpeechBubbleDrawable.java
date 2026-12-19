package com.bigfatfish.mobile;

import android.graphics.Canvas;
import android.graphics.ColorFilter;
import android.graphics.Outline;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.drawable.Drawable;

/**
 * White card with the app's blue bubble border and a centred down-pointing tail.
 *
 * The tail is drawn inside the view's extra bottom padding so a TextView can
 * use this as a normal background without a second child view. Dimensions are
 * scaled together with the mobile "气泡文字大小" slider.
 */
final class SpeechBubbleDrawable extends Drawable {
    static final float BASE_TAIL_HEIGHT_DP = 8.692f;
    static final float BASE_TAIL_HALF_WIDTH_DP = 8.692f;
    static final float BASE_RADIUS_DP = 14f;
    static final float BASE_BORDER_DP = 1f;

    private final float density;
    private final Paint fillPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint borderPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path tailFill = new Path();
    private final Path tailEdges = new Path();

    private float radiusPx;
    private float borderPx;
    private float tailHeightPx;
    private float tailHalfWidthPx;

    SpeechBubbleDrawable(float density, int fillColor, int borderColor) {
        this.density = density;
        fillPaint.setStyle(Paint.Style.FILL);
        fillPaint.setColor(fillColor);
        borderPaint.setStyle(Paint.Style.STROKE);
        borderPaint.setStrokeJoin(Paint.Join.ROUND);
        borderPaint.setStrokeCap(Paint.Cap.ROUND);
        borderPaint.setColor(borderColor);
        setScale(1f);
    }

    void setScale(float scale) {
        float s = Math.max(0.1f, scale);
        radiusPx = BASE_RADIUS_DP * density * s;
        borderPx = Math.max(1f, BASE_BORDER_DP * density * s);
        tailHeightPx = BASE_TAIL_HEIGHT_DP * density * s;
        tailHalfWidthPx = BASE_TAIL_HALF_WIDTH_DP * density * s;
        borderPaint.setStrokeWidth(borderPx);
        invalidateSelf();
    }

    @Override
    public void draw(Canvas canvas) {
        Rect bounds = getBounds();
        if (bounds.width() <= 0 || bounds.height() <= 0) return;
        float halfBorder = borderPx / 2f;
        float bodyBottom = bounds.bottom - tailHeightPx;
        if (bodyBottom <= bounds.top) return;
        RectF body = new RectF(
                bounds.left + halfBorder,
                bounds.top + halfBorder,
                bounds.right - halfBorder,
                bodyBottom - halfBorder);
        if (body.width() <= 0 || body.height() <= 0) return;

        float cx = bounds.exactCenterX();
        float baseY = body.bottom;
        float tipY = bounds.bottom - halfBorder;

        // Tail fill is drawn twice: after the card stroke so the card's bottom
        // outline does not run across the tail, mirroring the PC bubble.
        tailFill.reset();
        tailFill.moveTo(cx - tailHalfWidthPx, baseY);
        tailFill.lineTo(cx + tailHalfWidthPx, baseY);
        tailFill.lineTo(cx, tipY);
        tailFill.close();

        tailEdges.reset();
        tailEdges.moveTo(cx - tailHalfWidthPx, baseY);
        tailEdges.lineTo(cx, tipY);
        tailEdges.lineTo(cx + tailHalfWidthPx, baseY);

        canvas.drawRoundRect(body, radiusPx, radiusPx, fillPaint);
        canvas.drawRoundRect(body, radiusPx, radiusPx, borderPaint);
        canvas.drawPath(tailFill, fillPaint);
        canvas.drawPath(tailEdges, borderPaint);
    }

    @Override
    public void getOutline(Outline outline) {
        Rect bounds = getBounds();
        if (bounds.width() <= 0 || bounds.height() <= 0) return;
        float bodyBottom = bounds.bottom - tailHeightPx;
        if (bodyBottom <= bounds.top) return;
        outline.setRoundRect(bounds.left, bounds.top, bounds.right,
                Math.round(bodyBottom), radiusPx);
    }

    @Override
    public void setAlpha(int alpha) {
        fillPaint.setAlpha(alpha);
        borderPaint.setAlpha(alpha);
        invalidateSelf();
    }

    @Override
    public void setColorFilter(ColorFilter colorFilter) {
        fillPaint.setColorFilter(colorFilter);
        borderPaint.setColorFilter(colorFilter);
        invalidateSelf();
    }

    @Override
    public int getOpacity() {
        return PixelFormat.TRANSLUCENT;
    }
}
