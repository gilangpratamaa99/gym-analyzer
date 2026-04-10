#!/bin/bash
# ── GymAI Analyzer — Start Script ────────────────────────────────────

if [ -z "$ANTHROPIC_API_KEY" ]; then
  echo "ERROR: ANTHROPIC_API_KEY belum di-set!"
  echo ""
  echo "Jalankan dulu:"
  echo "  export ANTHROPIC_API_KEY='sk-ant-...'"
  echo ""
  exit 1
fi

echo "🏋️  GymAI Analyzer starting..."
echo "👉  Buka browser: http://localhost:5050"
echo "   Tekan Ctrl+C untuk stop."
echo ""

cd "$(dirname "$0")"
python3 app.py
