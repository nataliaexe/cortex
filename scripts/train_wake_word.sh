#!/usr/bin/env bash
# Treina modelo custom "Ei Cortex" (1-2h em CPU).
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
source .venv/bin/activate

echo "==============================================="
echo "  Treino de wake word: Ei Cortex"
echo "==============================================="
echo ""
echo "Esse processo leva 1-2 horas. Roda em background."
echo ""

read -p "Continuar? [s/N] " -n 1 -r
echo
if [[ ! $REPLY =~ ^[Ss]$ ]]; then
    exit 0
fi

python3 -c "
from cortex.voice.wake import train_custom_model
import sys
try:
    p = train_custom_model(
        phrases=['ei cortex', 'hey cortex', 'ok cortex', 'cortex'],
        n_samples_per_phrase=200,
        n_negative_samples=500,
        output_name='ei_cortex',
    )
    print(f'treino concluido: {p}')
except Exception as e:
    print(f'erro: {e}', file=sys.stderr)
    sys.exit(1)
"
