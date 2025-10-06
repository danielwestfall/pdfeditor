# PDF Accessibility Editor

A comprehensive Python GUI application for PDF accessibility remediation, featuring advanced tools for metadata editing, alt text management, compliance scoring, and accessibility tag transfer.

## 🚀 Quick Start

### Prerequisites
- Python 3.8+
- Required packages: `pip install -r requirements.txt`

### Running the Application
```powershell
python pdfedit.py
```

## ✨ Features

### 🏷️ **Template Management System**
- Create, edit, duplicate, and delete metadata templates
- Persistent template storage with JSON-based preferences
- Built-in and custom template support
- Enterprise-grade metadata standardization

### 📊 **Completion Dashboard** 
- Workspace scanning and progress tracking
- Document status overview with statistics
- Analytics for remediation planning
- Customizable folder selection for targeted scanning
- Export reports for project management

### ⚖️ **PDF/UA Compliance Scoring**
- Individual document analysis
- Batch analysis with 30-file processing
- Weighted scoring algorithm (Structure 30%, Images 25%, Forms 25%, Content 20%)
- Standards reference guide
- Detailed compliance reports

### 🔄 **Tag Transfer Tool**
- Transfer accessibility tags between similar PDFs
- Smart compatibility analysis
- Safe transfer with automatic backups
- Content structure mapping
- Validation and rollback capabilities

### 📝 **Core PDF Editing**
- Metadata editing with template application
- Alt text management for images and figures
- Form field accessibility enhancement
- Multi-format export (TXT, XLSX, CSV)

## 🏗️ Architecture

### Data Flow
1. **UI Initialization**: `App` class creates modern CTk interface with menubar and tabbed views
2. **PDF Loading**: PyMuPDF/PikePDF integration for document analysis and element extraction
3. **Content Analysis**: Advanced scanning for forms, figures, metadata, and accessibility features
4. **Template System**: JSON-based template storage and application
5. **Compliance Engine**: Multi-factor scoring algorithm for PDF/UA compliance assessment
6. **Export System**: Multiple output formats with detailed reporting

### Key Components
- **Template Engine**: `_edit_template_dialog()`, `save_prefs()`, template management
- **Dashboard System**: `show_completion_dashboard()`, workspace scanning, analytics
- **Compliance Tools**: `show_compliance_scoring()`, batch analysis, validation
- **Tag Transfer**: `show_tag_transfer_tool()`, compatibility analysis, safe transfer
- **Core Editing**: Element extraction, metadata management, alt text workflows

## ⚙️ Configuration

### Theme & Appearance
Edit constants in `pdfedit.py`:
```python
THEME_FONT_FAMILY = "Segoe UI"
THEME_FONT_SIZE = 12
THEME_ACCENT_COLOR = "#1f538d"
ACCESSIBLE_PALETTE = {"bg": "#fafafa", "fg": "#212121", "accent": "#1976d2"}
```

### Processing Limits
- Dashboard scanning: 50 files
- Compliance batch analysis: 30 files
- Configurable in respective methods

## 🧪 Testing

### Available Test Suites
```powershell
# Run smoke tests
python automated_smoke_test.py

# Run UI tests  
python test_ui.py

# Run full test suite
./run_tests.ps1
```

### Test Coverage
- Template management operations
- Dashboard scanning and analytics
- Compliance scoring algorithms
- Tag transfer compatibility
- PDF processing workflows

## 📁 File Structure

```
pdfedit.py              # Main application (9,600+ lines)
pdfedit_prefs.json      # Template preferences storage
requirements.txt        # Python dependencies
assets/                 # UI icons and resources
tests/                  # Test suite and utilities
.gitignore             # Repository exclusions
```

## 🛡️ Safety Features

### Data Protection
- Automatic backup creation before modifications
- Incremental PDF saves to preserve originals
- Comprehensive error handling and logging
- Graceful degradation for unsupported features

### Enterprise Safeguards
- Template validation and conflict resolution
- Batch processing limits to prevent system overload
- Memory management for large document collections
- Detailed audit trails for compliance workflows

## 🎯 Use Cases

### Individual Document Remediation
- Apply accessibility templates to standardize metadata
- Add alt text to images and figures
- Enhance form field accessibility
- Validate PDF/UA compliance

### Enterprise Batch Processing
- Scan document collections for compliance status
- Generate progress reports for remediation projects
- Transfer tags between template-based documents
- Analyze accessibility patterns across large datasets

### Compliance Management
- Track remediation progress with dashboard analytics
- Generate compliance scores for audit purposes
- Export detailed reports for stakeholder review
- Maintain accessibility standards across document workflows

## 🔧 Development

### Adding New Features
The application uses a modular design with clear separation between:
- UI components (CTk-based modern interface)
- PDF processing (PyMuPDF/PikePDF integration)
- Template system (JSON-based persistence)
- Analysis engines (compliance, compatibility)

### Extending Templates
Add new template categories in the template management system:
```python
# New template types can be added to built_in_templates
# Custom validation rules in template editing dialogs
```

### Custom Compliance Rules
Modify scoring algorithms in `_calculate_compliance_score()`:
```python
# Adjust weightings for different compliance factors
# Add new evaluation criteria for specific standards
```

## 📜 License

This project is designed for PDF accessibility remediation workflows and enterprise document management systems.

## 🤝 Contributing

When contributing:
1. Maintain the modular architecture
2. Add comprehensive error handling
3. Include test coverage for new features
4. Update documentation for API changes
5. Follow the established coding patterns

---

**Note**: This application handles sensitive document content. All PDF files and personal documents are excluded from version control via `.gitignore`.
