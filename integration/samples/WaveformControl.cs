using System;
using System.Collections.Generic;
using System.Drawing;
using System.Windows.Forms;

namespace HisVoice
{
    public class WaveformControl : Control
    {
        private const int Bars = 60;
        private readonly Queue<float> _levels = new Queue<float>();

        public WaveformControl()
        {
            DoubleBuffered = true;
            SetStyle(ControlStyles.ResizeRedraw, true);
            Height = 36;
        }

        public void Push(float level)
        {
            _levels.Enqueue(level);
            while (_levels.Count > Bars) _levels.Dequeue();
            Invalidate();
        }

        public void Clear() { _levels.Clear(); Invalidate(); }

        protected override void OnPaint(PaintEventArgs e)
        {
            e.Graphics.Clear(BackColor);
            if (_levels.Count == 0) return;

            float w = (float)Width / Bars;
            float mid = Height / 2f;
            using (var brush = new SolidBrush(Color.FromArgb(46, 160, 90)))
            {
                int i = Bars - _levels.Count;
                foreach (var lv in _levels)
                {
                    float h = Math.Max(2f, (float)Math.Sqrt(lv) * Height);
                    e.Graphics.FillRectangle(brush, i * w + 1, mid - h / 2, Math.Max(1f, w - 2), h);
                    i++;
                }
            }
        }
    }
}
