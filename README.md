# Inviteora — Canva-Style Invitation Design Studio

A full-featured online graphic & invitation design studio built with Python, Django, Django Templates, HTML5, CSS3, Vanilla JavaScript, and Fabric.js (SQLite locally, PostgreSQL supported in production).

## Implemented Features
- **Canva-Style Visual Studio (`/studio/` & `/design/<slug>/`)**:
  - **12 Left Sidebar Panels**: Design, Templates, Elements, Text, Photos, Uploads, Backgrounds, Frames, Shapes, Stickers, Graphics, and My Designs.
  - **Top Toolbar**: Project name, Undo/Redo (`Ctrl+Z`/`Ctrl+Y`), Zoom/Fit, Pan (`Space+Drag`), Resize Design (10 presets + Custom Dimensions), Save / Save as New (`Ctrl+S`), Autosave, Share, and Download (HD PNG, HD JPG, Multi-page Print PDF).
  - **Center Workspace**: Multi-page Fabric.js canvas, smart alignment snapping guides, multi-select, grouping (`Ctrl+G`), copy/paste/duplicate (`Ctrl+C`/`V`/`D`), arrow-key nudging, right-click context menu, and page navigation.
  - **Right Inspector**: Dynamic Properties panel (Text typography/outline/shadow/curved text, Image filters/borders/frame-crop, Shape/Vector fill/stroke/corner-radius) and drag-reorderable Layers panel synchronized with canvas selection.
- **Database-Backed Searchable Asset Library (`/api/assets/`)**:
  - Seeded SVG elements, stickers, decorative borders/arches, 11+ background styles, 7 clip-path photo frames, and 18 fonts across 7 categories (including Gujarati & Hindi Unicode fonts).
  - Full Django Admin management for `DesignCategory`, `AssetTag`, `DesignAsset`, `DesignFont`, `DesignTemplate`, `Design`, `DesignPage`, `UploadedAsset`, `UserFavorite`, and `DesignVersion`.
- **Secure Uploads (`/api/uploads/`)**:
  - Supports JPG, PNG, SVG (XML-parsed and sanitized to strip `<script>` and event handlers), and WebP with 8 MB limit and Pillow image optimization.
- **Marketplace & Preserved Features**:
  - 18 ceremony categories, 52 invitation templates, search, Trending/New/Free/Premium/Favorites filters, quick preview modal, user authentication, and My Designs dashboard (`/my-designs/`).

## Run Locally (Windows PowerShell)
```powershell
.\env\Scripts\python.exe manage.py migrate
.\env\Scripts\python.exe manage.py seed_templates
.\env\Scripts\python.exe manage.py runserver
```
Open `http://127.0.0.1:8000/` (or `http://127.0.0.1:8000/studio/` to jump straight into the blank design canvas) and `http://127.0.0.1:8000/admin/`.

Raster invitation uploads use Windows OCR when available. On non-Windows hosts, install Tesseract OCR and make its executable available on `PATH`; `INVITEORA_TESSERACT_CMD` can point to a custom executable and `INVITEORA_TESSERACT_LANG` selects installed language packs (default: `eng`). If neither OCR engine is available, the upload remains intact, category text layers are generated, and Admin marks the template for manual review.
