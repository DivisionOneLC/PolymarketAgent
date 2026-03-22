#!/usr/bin/env bash
# Quick setup script for polymarket-agent
set -e

echo "=== Polymarket Agent Setup ==="

# Create virtual environment
if [ ! -d ".venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv .venv
fi

echo "Activating virtual environment..."
source .venv/bin/activate

echo "Installing dependencies (editable with dev extras)..."
pip install -e ".[dev]"

# Create .env if it doesn't exist
if [ ! -f ".env" ]; then
    echo "Creating .env from template..."
    cp .env.example .env
    echo ""
    echo "IMPORTANT: Edit .env and add your API keys before running."
    echo "    Required: POLYMARKET_PRIVATE_KEY and ANTHROPIC_API_KEY (or OPENAI_API_KEY)"
else
    echo ".env already exists, skipping."
fi

echo ""
echo "Setup complete! Next steps:"
echo "   1. source .venv/bin/activate"
echo "   2. Edit .env with your API keys"
echo "   3. python main.py scan --limit 5"
