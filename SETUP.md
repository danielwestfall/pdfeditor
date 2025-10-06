# Setup Guide for PDF Accessibility Editor

## 📋 Prerequisites

- **Python 3.8 or higher**
- **Git** (for cloning the repository)
- **Windows PowerShell** (recommended for testing scripts)

## 🚀 Installation

### 1. Clone the Repository
```bash
git clone <your-repo-url>
cd pdf-accessibility-editor
```

### 2. Create Virtual Environment (Recommended)
```powershell
# Create virtual environment
python -m venv venv

# Activate virtual environment
# Windows PowerShell:
.\venv\Scripts\Activate.ps1

# Windows Command Prompt:
.\venv\Scripts\activate.bat
```

### 3. Install Dependencies
```powershell
pip install -r requirements.txt
```

### 4. Verify Installation
```powershell
# Run a quick test
python pdfedit.py
```

## 🧪 Running Tests

### Smoke Test (Quick Validation)
```powershell
python automated_smoke_test.py
```

### Full Test Suite
```powershell
./run_tests.ps1
```

### Individual Tests
```powershell
# UI tests
python test_ui.py

# Specific test files
python -m pytest tests/
```

## ⚙️ Configuration

### First Run Setup
1. Launch the application: `python pdfedit.py`
2. The app will create `pdfedit_prefs.json` automatically
3. Templates and settings are saved persistently

### Customizing Appearance
Edit the configuration constants in `pdfedit.py`:
```python
# Around line 50-100
THEME_FONT_FAMILY = "Segoe UI"
THEME_FONT_SIZE = 12
THEME_ACCENT_COLOR = "#1f538d"
```

## 📁 File Organization

### Essential Files
- `pdfedit.py` - Main application
- `pdfedit_prefs.json` - User preferences (auto-created)
- `requirements.txt` - Python dependencies
- `assets/` - UI icons and resources

### Development Files
- `tests/` - Test suite
- `automated_smoke_test.py` - Quick validation
- `run_tests.ps1` - Test runner script

## 🔧 Development Setup

### IDE Configuration
If using **VS Code** (recommended):
```json
// .vscode/settings.json
{
    "python.defaultInterpreterPath": "./venv/Scripts/python.exe",
    "python.linting.enabled": true,
    "python.linting.pylintEnabled": true
}
```

### Adding New Features
1. Follow the modular architecture
2. Add comprehensive error handling
3. Include test coverage
4. Update documentation

## 🚨 Troubleshooting

### Common Issues

#### ImportError: No module named 'customtkinter'
```powershell
pip install --upgrade customtkinter
```

#### PyMuPDF import errors
```powershell
pip uninstall PyMuPDF
pip install PyMuPDF>=1.23.0
```

#### Permission errors on Windows
Run PowerShell as Administrator:
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

### Performance Issues
- For large PDF collections, use the folder selection feature
- Dashboard scanning is limited to 50 files
- Compliance analysis processes up to 30 files per batch

## 📞 Support

### Logging
- Application logs are saved to `pdfedit.log`
- Check logs for detailed error information
- Test logs available in `tests.log`

### Debug Mode
Set logging level in `pdfedit.py`:
```python
# Change from INFO to DEBUG for verbose logging
logging.basicConfig(level=logging.DEBUG)
```

## 🎯 Quick Start Workflow

1. **Install and launch** the application
2. **Open a PDF** via File → Open PDF
3. **Apply templates** for standardized metadata
4. **Add alt text** to images and figures
5. **Run compliance analysis** via Tools → Compliance Scoring
6. **Export results** for documentation

## 📈 Advanced Features

### Batch Processing
- Use **Completion Dashboard** for workspace-wide analysis
- **Compliance Scoring** for PDF/UA assessment
- **Tag Transfer Tool** for template-based workflows

### Enterprise Integration
- Export reports in multiple formats
- Template-based standardization
- Audit trail and compliance tracking

---

**Ready to start improving PDF accessibility! 🎉**