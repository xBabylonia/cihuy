#!/bin/bash

echo "======================================"
echo "  Crypto Trading Bot - Installation  "
echo "======================================"
echo ""

# Check Python version
echo "Checking Python version..."
python_version=$(python3 --version 2>&1 | grep -oP '\d+\.\d+')
if (( $(echo "$python_version < 3.7" | bc -l) )); then
    echo "❌ Python 3.7 or higher required. Current version: $python_version"
    exit 1
fi
echo "✅ Python version: $python_version"
echo ""

# Create virtual environment
echo "Creating virtual environment..."
python3 -m venv venv
echo "✅ Virtual environment created"
echo ""

# Activate virtual environment
echo "Activating virtual environment..."
source venv/bin/activate
echo "✅ Virtual environment activated"
echo ""

# Upgrade pip
echo "Upgrading pip..."
pip install --upgrade pip
echo "✅ pip upgraded"
echo ""

# Install requirements
echo "Installing dependencies..."
pip install -r requirements.txt
echo "✅ All dependencies installed"
echo ""

# Create config file
if [ ! -f "config.py" ]; then
    echo "Creating config.py from template..."
    cp config_template.py config.py
    echo "✅ config.py created"
    echo ""
    echo "⚠️  IMPORTANT: Edit config.py and add your tokens!"
    echo ""
else
    echo "⚠️  config.py already exists, skipping..."
    echo ""
fi

# Installation complete
echo "======================================"
echo "  ✅ Installation Complete!          "
echo "======================================"
echo ""
echo "Next steps:"
echo "1. Edit config.py with your tokens"
echo "2. Activate venv: source venv/bin/activate"
echo "3. Run bot: python crypto_bot.py"
echo ""
echo "For Windows users:"
echo "1. Edit config.py with your tokens"
echo "2. Activate venv: venv\\Scripts\\activate"
echo "3. Run bot: python crypto_bot.py"
echo ""
