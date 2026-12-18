import base64
import io
import json
import os
import re
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
import tempfile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import (
    Category,
    Design,
    DesignAsset,
    DesignFont,
    DesignTemplate,
    DesignVersion,
    Invitation,
    InvitationTemplate,
    UploadedAsset,
    VideoAsset,
    VideoAudio,
    VideoExport,
    VideoProject,
    VideoScene,
    VideoTemplate,
)
from .seed_assets import sync_assets_and_fonts
from .seed_data import sync_seed_data
from .seed_video_data import VIDEO_CATEGORIES, sync_video_seed_data
from .video_renderer import generate_sample_video_clip_mp4, generate_synthesized_music_wav, probe_video_metadata


class InviteoraStudioTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)

    def test_seeded_categories_templates_assets_and_fonts(self):
        self.assertGreaterEqual(Category.objects.filter(is_active=True).count(), 18)
        self.assertGreaterEqual(InvitationTemplate.objects.filter(is_active=True).count(), 50)
        self.assertGreaterEqual(DesignTemplate.objects.filter(is_active=True).count(), 50)
        self.assertGreaterEqual(DesignAsset.objects.filter(is_active=True).count(), 40)
        self.assertGreaterEqual(DesignFont.objects.filter(is_active=True).count(), 18)

        for slug in [
            "royal-indian-wedding",
            "traditional-gujarati-wedding",
            "yellow-marigold-haldi",
            "illustrated-bride-mehndi",
            "purple-gold-dj-sangeet",
            "chhathi-ceremony",
            "naming-ceremony-naamkaran",
            "cradle-theme-baby",
            "cute-animal-baby",
            "sacred-satyanarayan-pujan",
            "royal-baraat-wedding-car",
        ]:
            self.assertTrue(InvitationTemplate.objects.filter(slug=slug, is_active=True).exists(), slug)

    def test_home_and_marketplace_filters(self):
        resp = self.client.get(reverse("home"))
        self.assertEqual(resp.status_code, 200)
        for text in [
            "Create Blank Design",
            "Every Celebration Deserves a Beautiful Invitation",
            "Designs Everyone Is Falling In Love With",
            "More Than Just an Invitation",
            "Choose Your Design",
            "Why Choose Inviteora",
            "Your Celebrations. Your Language.",
            "ગુજરાતી આમંત્રણ",
            "हिन्दी निमंत्रण",
            "Bring Your Invitations to Life",
            "Your Perfect Invitation Starts Here.",
            "Chhathi Ceremony",
            "Naming Ceremony",
            "New Invitation Designs",
            "Beautiful invitations for life's most meaningful celebrations.",
            "About Us",
            "Privacy Policy",
        ]:
            self.assertContains(resp, text)

        for route_name in ("about", "contact", "faqs", "privacy", "terms"):
            info_resp = self.client.get(reverse(route_name))
            self.assertEqual(info_resp.status_code, 200)

        resp_search = self.client.get(reverse("template_list"), {"q": "marigold"})
        self.assertEqual(resp_search.status_code, 200)
        self.assertContains(resp_search, "Yellow Marigold Theme")

        for flt in ("trending", "new", "premium", "free"):
            r = self.client.get(reverse("template_list"), {"filter": flt})
            self.assertEqual(r.status_code, 200)

        resp_palette = self.client.get(reverse("template_list"), {"palette": "Royal Red & Gold"})
        self.assertEqual(resp_palette.status_code, 200)
        self.assertContains(resp_palette, "Royal Indian Wedding")

    def test_searchable_assets_api(self):
        # Search flowers
        r_flower = self.client.get(reverse("api_assets"), {"type": "element", "q": "flower"})
        self.assertEqual(r_flower.status_code, 200)
        flower_names = [a["name"] for a in r_flower.json()["results"]]
        self.assertTrue(any("Rose" in n or "Marigold" in n or "Lotus" in n for n in flower_names))

        # Search baby
        r_baby = self.client.get(reverse("api_assets"), {"type": "element", "q": "baby"})
        self.assertEqual(r_baby.status_code, 200)
        baby_names = [a["name"] for a in r_baby.json()["results"]]
        self.assertTrue(any("Baby" in n for n in baby_names))

        # Search wedding
        r_wed = self.client.get(reverse("api_assets"), {"type": "element", "q": "wedding"})
        self.assertEqual(r_wed.status_code, 200)
        self.assertGreaterEqual(r_wed.json()["total"], 3)

        # Backgrounds and frames
        r_bg = self.client.get(reverse("api_assets"), {"type": "background"})
        self.assertGreaterEqual(r_bg.json()["total"], 11)
        r_fr = self.client.get(reverse("api_assets"), {"type": "frame"})
        self.assertEqual(r_fr.json()["total"], 7)

    def test_canva_studio_blank_and_template_routes(self):
        r_blank = self.client.get(reverse("studio_blank"), {"width": 640, "height": 640, "preset": "Instagram Post"})
        self.assertEqual(r_blank.status_code, 200)
        self.assertContains(r_blank, "fabric.min.js")
        self.assertContains(r_blank, "canva_studio.js")
        self.assertContains(r_blank, "Instagram Post")

        tpl = InvitationTemplate.objects.get(slug="traditional-gujarati-wedding")
        r_tpl = self.client.get(reverse("editor", kwargs={"slug": tpl.slug}))
        self.assertEqual(r_tpl.status_code, 200)
        self.assertContains(r_tpl, "studio-boot-data")

        # Classic fallback preserved
        r_classic = self.client.get(reverse("editor", kwargs={"slug": tpl.slug}), {"classic": "1"})
        self.assertEqual(r_classic.status_code, 200)
        self.assertContains(r_classic, "studio-initial-config")

    def test_uploads_validation_sanitization_and_reuse(self):
        user = get_user_model().objects.create_user(username="uploader", password="SafePassword123!")
        self.client.force_login(user)

        # Valid PNG upload
        buf = io.BytesIO()
        Image.new("RGB", (300, 300), color=(220, 180, 140)).save(buf, format="PNG")
        png_file = SimpleUploadedFile("couple.png", buf.getvalue(), content_type="image/png")
        r_up = self.client.post(reverse("api_uploads"), {"file": png_file, "asset_kind": "photo"})
        self.assertEqual(r_up.status_code, 201)
        up_data = r_up.json()["asset"]
        self.assertEqual(up_data["width"], 300)

        # Malicious SVG upload should be sanitized
        dirty_svg = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><script>alert(2)</script><circle cx="20" cy="20" r="10" onclick="evil()"/></svg>'
        svg_file = SimpleUploadedFile("icon.svg", dirty_svg, content_type="image/svg+xml")
        r_svg = self.client.post(reverse("api_uploads"), {"file": svg_file, "asset_kind": "graphic"})
        self.assertEqual(r_svg.status_code, 201)
        saved_svg = UploadedAsset.objects.get(pk=r_svg.json()["asset"]["id"])
        stored_text = saved_svg.file.read().decode("utf-8")
        self.assertNotIn("<script", stored_text.lower())
        self.assertNotIn("onload", stored_text.lower())
        self.assertNotIn("onclick", stored_text.lower())

        # Invalid extension rejected
        bad_file = SimpleUploadedFile("bad.txt", b"hello", content_type="text/plain")
        r_bad = self.client.post(reverse("api_uploads"), {"file": bad_file})
        self.assertEqual(r_bad.status_code, 400)

        # Delete upload
        r_del = self.client.post(reverse("api_delete_upload", kwargs={"pk": up_data["id"]}))
        self.assertEqual(r_del.status_code, 200)

    def test_canva_design_save_unicode_multipage_share_and_favorites(self):
        user = get_user_model().objects.create_user(username="canvauser", password="SafePassword123!")
        self.client.force_login(user)

        tpl = InvitationTemplate.objects.get(slug="traditional-gujarati-wedding")
        fav_r = self.client.post(
            reverse("api_toggle_favorite"),
            data=json.dumps({"template_id": tpl.id}),
            content_type="application/json",
        )
        self.assertEqual(fav_r.status_code, 200)
        self.assertTrue(fav_r.json()["favorited"])

        pages = [
            {
                "page_number": 1,
                "name": "Gujarati Front",
                "background_color": "#7d141d",
                "canvas_json": {
                    "version": "5.3.0",
                    "objects": [
                        {
                            "type": "i-text",
                            "text": "|| શ્રી ગણેશાય નમઃ || શુભ લગ્ન કંકોત્રી",
                            "fontFamily": "Noto Serif Gujarati",
                            "fill": "#fff4df",
                        },
                        {
                            "type": "i-text",
                            "text": "शुभ विवाह निमंत्रण",
                            "fontFamily": "Noto Sans Devanagari",
                            "fill": "#f2b84b",
                        },
                    ],
                },
            },
            {
                "page_number": 2,
                "name": "RSVP Page",
                "background_color": "#fbf6ee",
                "canvas_json": {"version": "5.3.0", "objects": []},
            },
        ]

        save_r = self.client.post(
            reverse("api_design_save"),
            data=json.dumps(
                {
                    "title": "Patel Wedding Suite",
                    "width": 500,
                    "height": 700,
                    "size_preset": "Wedding Invitation Portrait",
                    "legacy_template_slug": tpl.slug,
                    "create_version": True,
                    "pages": pages,
                }
            ),
            content_type="application/json",
        )
        self.assertEqual(save_r.status_code, 200)
        saved_json = save_r.json()
        self.assertTrue(saved_json["saved"])

        design = Design.objects.get(pk=saved_json["design_id"])
        self.assertEqual(design.pages.count(), 2)
        self.assertEqual(DesignVersion.objects.filter(design=design).count(), 1)
        p1_json = json.dumps(design.pages.first().canvas_json, ensure_ascii=False)
        self.assertIn("શ્રી ગણેશાય નમઃ", p1_json)
        self.assertIn("शुभ विवाह निमंत्रण", p1_json)

        # Edit route & Share route
        self.assertEqual(self.client.get(reverse("studio_edit_design", kwargs={"pk": design.id})).status_code, 200)
        share_r = self.client.get(reverse("design_share", kwargs={"token": design.share_token}))
        self.assertEqual(share_r.status_code, 200)
        self.assertContains(share_r, "Patel Wedding Suite")

        # Dashboard lists Studio Design and Favorites
        dash_r = self.client.get(reverse("my_designs"))
        self.assertEqual(dash_r.status_code, 200)
        self.assertContains(dash_r, "Patel Wedding Suite")
        self.assertContains(dash_r, "Traditional Gujarati Wedding")

    def test_multipage_export_pdf_endpoint(self):
        img = Image.new("RGB", (100, 140), color=(250, 240, 220))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        data_url = f"data:image/png;base64,{b64}"

        resp = self.client.post(
            reverse("export_pdf"),
            data=json.dumps({"pages_data": [data_url, data_url], "filename": "suite.pdf"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "application/pdf")
        self.assertTrue(resp.content.startswith(b"%PDF-"))

        bad_resp = self.client.post(
            reverse("export_pdf"),
            data=json.dumps({"image_data": "invalid"}),
            content_type="application/json",
        )
        self.assertEqual(bad_resp.status_code, 400)

    def test_studio_default_and_custom_dimensions(self):
        # Regression test: opening a template without ?width/&height must NOT clamp to 120x120
        r_haldi = self.client.get(reverse("editor", kwargs={"slug": "illustrated-couple-haldi"}))
        self.assertEqual(r_haldi.status_code, 200)
        self.assertContains(r_haldi, '"width": 500')
        self.assertContains(r_haldi, '"height": 700')

        r_blank = self.client.get(reverse("studio_blank"))
        self.assertEqual(r_blank.status_code, 200)
        self.assertContains(r_blank, '"width": 500')
        self.assertContains(r_blank, '"height": 700')

        r_land = self.client.get(reverse("editor", kwargs={"slug": "luxury-floral-wedding"}), {"width": 700, "height": 500})
        self.assertEqual(r_land.status_code, 200)
        self.assertContains(r_land, '"width": 700')
        self.assertContains(r_land, '"height": 500')

        r_sq = self.client.get(reverse("studio_blank"), {"width": 600, "height": 600})
        self.assertEqual(r_sq.status_code, 200)
        self.assertContains(r_sq, '"width": 600')
        self.assertContains(r_sq, '"height": 600')

    def test_22_element_categories_and_library_api(self):
        expected_slugs = [
            "floral-decorations", "wedding-decorations", "indian-traditional-motifs",
            "mandala", "borders", "frames", "corners", "dividers",
            "background-decorations", "hearts", "rings", "flowers", "leaves",
            "wedding-couple-illustrations", "ganesh-illustrations", "kalash",
            "diyas", "peacock", "paisley", "abstract-shapes", "stickers", "icons",
        ]
        from .models import DesignCategory
        for s in expected_slugs:
            self.assertTrue(DesignCategory.objects.filter(slug=s, is_active=True).exists(), s)

        r_lib = self.client.get(reverse("api_assets"), {"type": "library", "per_page": 60})
        self.assertEqual(r_lib.status_code, 200)
        data = r_lib.json()
        self.assertGreaterEqual(data["total"], 35)
        for item in data["results"]:
            self.assertTrue(item["svg_content"] or item["thumbnail_url"] or item["file_url"])

    def test_admin_template_json_zip_and_element_upload_workflow(self):
        import zipfile
        admin_user = get_user_model().objects.create_superuser(
            username="studioadmin", email="admin@inviteora.test", password="AdminPassword123!"
        )
        self.client.force_login(admin_user)
        wedding_cat = Category.objects.get(slug="wedding")

        # 1. Upload PNG & SVG elements through Django Admin
        from .models import DesignCategory
        floral_cat = DesignCategory.objects.get(slug="floral-decorations")

        png_buf = io.BytesIO()
        Image.new("RGBA", (180, 180), color=(225, 112, 140, 255)).save(png_buf, format="PNG")
        png_el = SimpleUploadedFile("floral_stamp.png", png_buf.getvalue(), content_type="image/png")

        r_el = self.client.post(
            reverse("admin:studio_designasset_add"),
            {
                "name": "Admin Rose Stamp PNG",
                "slug": "admin-rose-stamp-png",
                "asset_type": "element",
                "category": floral_cat.id,
                "file": png_el,
                "default_color": "#e1708c",
                "tags_text": "floral, rose, admin-test",
                "is_active": "on",
                "sort_order": 0,
            },
        )
        self.assertEqual(r_el.status_code, 302)
        created_asset = DesignAsset.objects.get(slug="admin-rose-stamp-png")
        self.assertTrue(created_asset.file)
        self.assertTrue(created_asset.thumbnail)
        self.assertFalse(created_asset.is_vector)

        # Element appears in library API
        api_el = self.client.get(reverse("api_assets"), {"type": "library", "q": "admin-test"})
        self.assertEqual(api_el.status_code, 200)
        self.assertEqual(api_el.json()["results"][0]["name"], "Admin Rose Stamp PNG")

        # 2. Upload ZIP template bundle via Django Admin
        prev_buf = io.BytesIO()
        Image.new("RGB", (300, 420), color=(250, 240, 225)).save(prev_buf, format="PNG")
        asset_buf = io.BytesIO()
        Image.new("RGBA", (120, 120), color=(200, 157, 84, 255)).save(asset_buf, format="PNG")

        design_payload = {
            "version": "5.3.0",
            "width": 600,
            "height": 840,
            "background": "#fcf7ee",
            "objects": [
                {"type": "image", "src": "assets/crest.png", "left": 300, "top": 140, "originX": "center", "originY": "center"},
                {"type": "textbox", "text": "Royal Admin Wedding", "left": 300, "top": 360, "width": 420, "originX": "center", "originY": "center", "fontSize": 36, "fontFamily": "Playfair Display", "fill": "#49382f"},
            ],
        }
        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w") as zf:
            zf.writestr("design.json", json.dumps(design_payload))
            zf.writestr("preview.png", prev_buf.getvalue())
            zf.writestr("assets/crest.png", asset_buf.getvalue())
        zip_file = SimpleUploadedFile("royal_bundle.zip", zip_buf.getvalue(), content_type="application/zip")

        r_tpl = self.client.post(
            reverse("admin:studio_invitationtemplate_add"),
            {
                "title": "Admin Bundle Wedding",
                "slug": "admin-bundle-wedding",
                "category": wedding_cat.id,
                "subtitle": "Uploaded via ZIP in Admin",
                "canvas_width": 600,
                "canvas_height": 840,
                "orientation": "portrait",
                "theme_color": "#fcf7ee",
                "secondary_color": "#efe4d2",
                "accent_color": "#c89d54",
                "text_color": "#49382f",
                "font_family": "DM Sans",
                "heading_font": "Playfair Display",
                "script_font": "Great Vibes",
                "layout_style": "mughal-arch",
                "motif_key": "ganesh_mandala",
                "texture_style": "silk",
                "palette_name": "Ivory & Champagne Gold",
                "zip_bundle": zip_file,
                "is_featured": "on",
                "is_active": "on",
                "display_order": 0,
                "default_data": "{}",
            },
        )
        self.assertEqual(r_tpl.status_code, 302)
        tpl = InvitationTemplate.objects.get(slug="admin-bundle-wedding")
        self.assertEqual(tpl.canvas_width, 600)
        self.assertEqual(tpl.canvas_height, 840)
        self.assertTrue(tpl.preview_image)
        self.assertTrue(tpl.thumbnail_image)
        self.assertIn("/media/templates/assets/admin-bundle-wedding/crest.png", json.dumps(tpl.canvas_json))

        # Appears in public gallery, category, detail API, and editor
        gal_r = self.client.get(reverse("template_list"))
        self.assertContains(gal_r, "Admin Bundle Wedding")
        cat_r = self.client.get(reverse("category_detail", kwargs={"slug": "wedding"}))
        self.assertContains(cat_r, "Admin Bundle Wedding")
        detail_r = self.client.get(reverse("api_template_detail", kwargs={"slug": "admin-bundle-wedding"}))
        self.assertEqual(detail_r.status_code, 200)
        self.assertEqual(detail_r.json()["template"]["canvas_width"], 600)
        ed_r = self.client.get(reverse("editor", kwargs={"slug": "admin-bundle-wedding"}))
        self.assertEqual(ed_r.status_code, 200)
        self.assertContains(ed_r, "Royal Admin Wedding")

    def test_private_designs_not_exposed_publicly(self):
        owner = get_user_model().objects.create_user(username="owner1", password="SafePassword123!")
        other = get_user_model().objects.create_user(username="other1", password="SafePassword123!")
        design = Design.objects.create(user=owner, title="Private Secret Card", width=500, height=700)

        # Anonymous user cannot list or fetch detail
        r_anon_list = self.client.get(reverse("api_designs_list"))
        self.assertFalse(r_anon_list.json()["authenticated"])
        self.assertEqual(r_anon_list.json()["results"], [])
        r_anon_detail = self.client.get(reverse("api_design_detail", kwargs={"pk": design.pk}))
        self.assertEqual(r_anon_detail.status_code, 302)

        # Another authenticated user cannot open or fetch owner's design
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse("api_design_detail", kwargs={"pk": design.pk})).status_code, 404)
        self.assertEqual(self.client.get(reverse("studio_edit_design", kwargs={"pk": design.pk})).status_code, 404)
        self.assertEqual(self.client.post(reverse("api_design_duplicate", kwargs={"pk": design.pk})).status_code, 404)

    def test_blank_canvas_create_flow_duplicate_and_admin_save_as_template(self):
        # 1. /create/ screen shows all 3 options and requested sizes
        r_create = self.client.get(reverse("create_design"))
        self.assertEqual(r_create.status_code, 200)
        for label in [
            "Choose a Template",
            "Create a Blank Design",
            "Choose a Custom Size",
            "Wedding Portrait",
            "Wedding Landscape",
            "A4 Portrait",
            "A4 Landscape",
            "Instagram Post",
            "Instagram Story",
            "WhatsApp Invitation",
            "Square Invitation",
        ]:
            self.assertContains(r_create, label)

        # 2. Blank canvas opens empty with selected dimensions and background
        r_story = self.client.get(
            reverse("studio_blank"),
            {"width": 1080, "height": 1920, "preset": "Instagram Story", "blank": "1", "bg": "#ffffff"},
        )
        self.assertEqual(r_story.status_code, 200)
        self.assertContains(r_story, '"width": 1080')
        self.assertContains(r_story, '"height": 1920')
        self.assertContains(r_story, '"force_blank": true')
        self.assertNotContains(r_story, "cs-btn-save-template")  # Not shown to anonymous user

        # 3. Regular user saves personal blank design -> NOT published as template, cannot call publish API
        user = get_user_model().objects.create_user(username="creator1", password="SafePassword123!")
        self.client.force_login(user)
        r_user_studio = self.client.get(reverse("studio_blank"), {"blank": "1"})
        self.assertNotContains(r_user_studio, "cs-btn-save-template")

        before_tpl_count = InvitationTemplate.objects.count()
        save_r = self.client.post(
            reverse("api_design_save"),
            data=json.dumps({
                "title": "My Blank Birthday Invite",
                "width": 600,
                "height": 600,
                "size_preset": "Square Invitation",
                "pages": [{
                    "page_number": 1,
                    "name": "Page 1",
                    "background_color": "#ffffff",
                    "canvas_json": {
                        "version": "5.3.0",
                        "background": "#ffffff",
                        "objects": [{"type": "textbox", "text": "You're Invited!", "left": 300, "top": 200, "styles": {}}],
                    },
                }],
            }),
            content_type="application/json",
        )
        self.assertEqual(save_r.status_code, 200)
        self.assertEqual(InvitationTemplate.objects.count(), before_tpl_count)  # Personal design is NOT a public template

        # User can duplicate their own design
        design_id = save_r.json()["design_id"]
        dup_r = self.client.post(reverse("api_design_duplicate", kwargs={"pk": design_id}))
        self.assertEqual(dup_r.status_code, 201)
        self.assertEqual(Design.objects.filter(user=user).count(), 2)

        # Regular user forbidden from publishing template
        pub_forbidden = self.client.post(
            reverse("api_publish_template"),
            data=json.dumps({"title": "Unauthorized Template", "width": 600, "height": 600}),
            content_type="application/json",
        )
        self.assertEqual(pub_forbidden.status_code, 403)

        # 4. Admin can save as template (pending approval -> then approved & visible)
        admin_user = get_user_model().objects.create_superuser(
            username="tplpublisher", email="pub@inviteora.test", password="AdminPassword123!"
        )
        self.client.force_login(admin_user)
        r_admin_studio = self.client.get(reverse("studio_blank"), {"blank": "1"})
        self.assertContains(r_admin_studio, "cs-btn-save-template")

        pub_pending = self.client.post(
            reverse("api_publish_template"),
            data=json.dumps({
                "title": "Blank Canvas Royal Draft",
                "category_slug": "wedding",
                "width": 600,
                "height": 600,
                "approve_immediately": False,
                "pages": [{
                    "page_number": 1,
                    "name": "Page 1",
                    "canvas_json": {"version": "5.3.0", "background": "#fff8ec", "objects": [{"type": "textbox", "text": "Shubh Vivah", "left": 300, "top": 260, "styles": {}}]},
                }],
            }),
            content_type="application/json",
        )
        self.assertEqual(pub_pending.status_code, 201)
        tpl = InvitationTemplate.objects.get(pk=pub_pending.json()["template_id"])
        self.assertFalse(tpl.is_active)
        self.assertNotContains(self.client.get(reverse("template_list")), "Blank Canvas Royal Draft")

        # After admin approves, it appears in public gallery and opens in studio
        tpl.is_active = True
        tpl.save()
        self.assertContains(self.client.get(reverse("template_list")), "Blank Canvas Royal Draft")
        self.assertEqual(self.client.get(reverse("editor", kwargs={"slug": tpl.slug})).status_code, 200)

    def test_template_mapping_no_silent_fallback_and_exact_design_json(self):
        """Templates must load their exact Design JSON by ID/slug and never silently fall back to cream/gold defaults."""
        import re
        from PIL import Image

        mehndi_cat, _ = Category.objects.get_or_create(slug="mehndi", defaults={"name": "Mehndi"})

        # 1. Template with preview_image ONLY (missing canvas_json & empty default_data)
        buf = io.BytesIO()
        Image.new("RGB", (200, 280), "#ea580c").save(buf, format="PNG")
        missing_tpl = InvitationTemplate.objects.create(
            title="Aisha Test Missing JSON",
            slug="aisha-test-missing-json",
            category=mehndi_cat,
            canvas_width=800,
            canvas_height=1120,
            orientation="portrait",
            preview_image=SimpleUploadedFile("aisha_orange.png", buf.getvalue(), content_type="image/png"),
            canvas_json={},
            default_data={},
            is_active=True,
        )
        self.assertFalse(missing_tpl.has_valid_design_json())
        self.assertFalse(missing_tpl.has_editable_design_json())
        self.assertTrue(missing_tpl.has_preview_available())
        self.assertFalse(missing_tpl.is_editor_ready())

        r_gallery_missing = self.client.get(reverse("category_detail", kwargs={"slug": "mehndi"}))
        self.assertContains(r_gallery_missing, f'/design/{missing_tpl.slug}/?template_id={missing_tpl.id}')
        self.assertContains(r_gallery_missing, "Incomplete")
        r_missing = self.client.get(reverse("editor", kwargs={"slug": missing_tpl.slug}), {"template_id": missing_tpl.id})
        self.assertEqual(r_missing.status_code, 200)
        m = re.search(r'<script id="studio-boot-data" type="application/json">(.*?)</script>', r_missing.content.decode("utf-8"), re.S)
        self.assertIsNotNone(m)
        boot_missing = json.loads(m.group(1))
        self.assertEqual(boot_missing["template_id"], missing_tpl.id)
        self.assertFalse(boot_missing["template_config"]["has_design_json"])
        self.assertEqual(boot_missing["template_config"]["defaults"], {})

        # 2. Orange Mehndi template WITH real editable Design JSON vs cream/gold Wedding template
        orange_json = {
            "version": "5.3.0",
            "width": 800,
            "height": 1120,
            "background": "#ffedd5",
            "objects": [
                {"type": "textbox", "text": "Aisha's Mehndi Ceremony", "left": 400, "top": 360, "originX": "center", "originY": "center", "fill": "#9a3412", "fontSize": 48, "styles": {}},
            ],
        }
        orange_tpl = InvitationTemplate.objects.create(
            title="Aisha's Orange Mehndi",
            slug="aishas-orange-mehndi-test",
            category=mehndi_cat,
            canvas_width=800,
            canvas_height=1120,
            orientation="portrait",
            preview_image=SimpleUploadedFile("orange_card.png", buf.getvalue(), content_type="image/png"),
            canvas_json=orange_json,
            default_data={},
            is_active=True,
        )
        self.assertTrue(orange_tpl.has_valid_design_json())
        self.assertTrue(orange_tpl.has_editable_design_json())
        self.assertTrue(orange_tpl.is_editor_ready())

        # Gallery link must pass exact ?template_id=<id>
        r_gallery = self.client.get(reverse("template_list"), {"category": "mehndi"})
        self.assertContains(r_gallery, f'/design/{orange_tpl.slug}/?template_id={orange_tpl.id}')

        # Opening orange Mehndi returns orange Design JSON (not cream/gold)
        r_orange = self.client.get(reverse("editor", kwargs={"slug": orange_tpl.slug}), {"template_id": orange_tpl.id})
        m_o = re.search(r'<script id="studio-boot-data" type="application/json">(.*?)</script>', r_orange.content.decode("utf-8"), re.S)
        boot_o = json.loads(m_o.group(1))
        self.assertEqual(boot_o["template_id"], orange_tpl.id)
        self.assertTrue(boot_o["template_config"]["has_design_json"])
        self.assertFalse(boot_o["template_config"]["has_procedural_design"])
        self.assertEqual(boot_o["template_config"]["canvas_json"]["background"], "#ffedd5")
        self.assertEqual(boot_o["template_config"]["canvas_json"]["objects"][0]["text"], "Aisha's Mehndi Ceremony")

        # Opening cream/gold Wedding template returns its own wedding template
        wedding_tpl = InvitationTemplate.objects.get(slug="luxury-floral-wedding")
        r_wed = self.client.get(reverse("editor", kwargs={"slug": wedding_tpl.slug}), {"template_id": wedding_tpl.id})
        m_w = re.search(r'<script id="studio-boot-data" type="application/json">(.*?)</script>', r_wed.content.decode("utf-8"), re.S)
        boot_w = json.loads(m_w.group(1))
        self.assertEqual(boot_w["template_id"], wedding_tpl.id)
        self.assertEqual(boot_w["template_slug"], "luxury-floral-wedding")
        self.assertNotEqual(boot_w["template_config"]["theme_color"], "#ffedd5")

        # Mismatched template_id and slug must fail (404), never silently load the other template
        r_mismatch = self.client.get(reverse("editor", kwargs={"slug": orange_tpl.slug}), {"template_id": wedding_tpl.id})
        self.assertEqual(r_mismatch.status_code, 404)

    def test_admin_independent_preview_and_design_json_updates(self):
        """Admin updating preview_image preserves canvas_json and refreshes thumbnail; updating canvas_json preserves preview_image."""
        from PIL import Image

        admin_user = get_user_model().objects.create_superuser(
            username="admin_tpl_map", email="map@inviteora.test", password="AdminPassword123!"
        )
        self.client.force_login(admin_user)
        r_admin_list = self.client.get(reverse("admin:studio_invitationtemplate_changelist"))
        self.assertEqual(r_admin_list.status_code, 200)
        for label in (
            "Preview Available",
            "Editable Design JSON Available",
            "Assets Available",
            "Template Ready",
        ):
            self.assertContains(r_admin_list, label)
        mehndi_cat, _ = Category.objects.get_or_create(slug="mehndi", defaults={"name": "Mehndi"})

        def _png(color):
            b = io.BytesIO()
            Image.new("RGB", (300, 420), color).save(b, format="PNG")
            return b.getvalue()

        first_json = {"version": "5.3.0", "width": 800, "height": 1120, "background": "#ffedd5", "objects": [{"type": "textbox", "text": "Mehndi Night", "left": 400, "top": 400, "styles": {}}]}
        r_add = self.client.post(
            reverse("admin:studio_invitationtemplate_add"),
            data={
                "title": "Admin Independent Mehndi",
                "slug": "admin-independent-mehndi",
                "category": mehndi_cat.id,
                "subtitle": "Vibrant Orange",
                "description": "",
                "canvas_width": 800,
                "canvas_height": 1120,
                "orientation": "portrait",
                "canvas_json": json.dumps(first_json),
                "theme_color": "#ead9c5",
                "secondary_color": "#fdf8f0",
                "accent_color": "#c89d54",
                "text_color": "#3c2a1e",
                "font_family": "DM Sans",
                "heading_font": "Playfair Display",
                "script_font": "Great Vibes",
                "layout_style": "mehndi-mandala",
                "motif_key": "peacock",
                "texture_style": "matte-ivory",
                "palette_name": "Marigold & Henna",
                "default_data": "{}",
                "display_order": 5,
                "is_active": "on",
                "preview_image": SimpleUploadedFile("prev1.png", _png("#ea580c"), content_type="image/png"),
            },
            follow=True,
        )
        self.assertEqual(r_add.status_code, 200)
        tpl = InvitationTemplate.objects.get(slug="admin-independent-mehndi")
        orig_thumb = tpl.thumbnail_image.name
        self.assertTrue(orig_thumb)
        self.assertEqual(tpl.canvas_json["background"], "#ffedd5")

        # Update ONLY preview_image -> thumbnail refreshes, canvas_json stays intact
        r_edit_prev = self.client.post(
            reverse("admin:studio_invitationtemplate_change", args=[tpl.id]),
            data={
                "title": tpl.title,
                "slug": tpl.slug,
                "category": mehndi_cat.id,
                "subtitle": tpl.subtitle,
                "description": tpl.description,
                "canvas_width": tpl.canvas_width,
                "canvas_height": tpl.canvas_height,
                "orientation": tpl.orientation,
                "canvas_json": json.dumps(tpl.canvas_json),
                "theme_color": tpl.theme_color,
                "secondary_color": tpl.secondary_color,
                "accent_color": tpl.accent_color,
                "text_color": tpl.text_color,
                "font_family": tpl.font_family,
                "heading_font": tpl.heading_font,
                "script_font": tpl.script_font,
                "layout_style": tpl.layout_style,
                "motif_key": tpl.motif_key,
                "texture_style": tpl.texture_style,
                "palette_name": tpl.palette_name,
                "default_data": "{}",
                "display_order": 5,
                "is_active": "on",
                "preview_image": SimpleUploadedFile("prev2.png", _png("#f97316"), content_type="image/png"),
            },
            follow=True,
        )
        self.assertEqual(r_edit_prev.status_code, 200)
        tpl.refresh_from_db()
        self.assertNotEqual(tpl.thumbnail_image.name, orig_thumb)
        self.assertEqual(tpl.canvas_json["objects"][0]["text"], "Mehndi Night")

    def test_admin_readiness_filters_missing_assets_and_audit_command(self):
        from django.core.management import call_command

        admin_user = get_user_model().objects.create_superuser(
            username="admin_audit", email="audit@inviteora.test", password="AdminPassword123!"
        )
        self.client.force_login(admin_user)
        haldi_cat, _ = Category.objects.get_or_create(slug="haldi", defaults={"name": "Haldi"})

        buf = io.BytesIO()
        Image.new("RGB", (200, 280), "#f59e0b").save(buf, format="PNG")

        # Incomplete template (preview image only, no editable JSON or defaults)
        r_inc = self.client.post(
            reverse("admin:studio_invitationtemplate_add"),
            data={
                "title": "Preview Only Haldi Incomplete",
                "slug": "preview-only-haldi-incomplete",
                "category": haldi_cat.id,
                "subtitle": "Preview only",
                "canvas_width": 500,
                "canvas_height": 700,
                "orientation": "portrait",
                "canvas_json": "{}",
                "theme_color": "#fff7d6",
                "secondary_color": "#fde68a",
                "accent_color": "#d97706",
                "text_color": "#451a03",
                "font_family": "DM Sans",
                "heading_font": "Playfair Display",
                "script_font": "Great Vibes",
                "layout_style": "marigold-toran",
                "motif_key": "marigold_urli",
                "texture_style": "silk",
                "palette_name": "Orange & Yellow",
                "default_data": "{}",
                "display_order": 99,
                "is_featured": "on",
                "is_trending": "on",
                "is_active": "on",
                "preview_image": SimpleUploadedFile("haldi_prev.png", buf.getvalue(), content_type="image/png"),
            },
            follow=True,
        )
        self.assertEqual(r_inc.status_code, 200)
        inc_tpl = InvitationTemplate.objects.get(slug="preview-only-haldi-incomplete")
        self.assertTrue(inc_tpl.has_preview_available())
        self.assertFalse(inc_tpl.has_editable_design_json())
        self.assertFalse(inc_tpl.is_editor_ready())
        self.assertFalse(inc_tpl.is_featured)
        self.assertFalse(inc_tpl.is_trending)

        # Template referencing missing asset path
        broken_assets_tpl = InvitationTemplate.objects.create(
            title="Broken Asset Haldi",
            slug="broken-asset-haldi",
            category=haldi_cat,
            canvas_width=500,
            canvas_height=700,
            canvas_json={
                "version": "5.3.0",
                "background": "#fff7d6",
                "objects": [{"type": "image", "src": "/media/templates/assets/does-not-exist/missing.svg"}],
            },
            default_data={},
            is_active=True,
        )
        self.assertTrue(broken_assets_tpl.has_editable_design_json())
        self.assertFalse(broken_assets_tpl.has_available_assets())
        self.assertFalse(broken_assets_tpl.is_editor_ready())
        cfg = broken_assets_tpl.get_design_config()
        self.assertFalse(cfg["is_editor_ready"])
        self.assertFalse(cfg["has_available_assets"])
        self.assertEqual(cfg["missing_assets"], ["templates/assets/does-not-exist/missing.svg"])

        # Admin readiness filter views
        for flt, expected_title, excluded_title in [
            ("incomplete", "Preview Only Haldi Incomplete", "Yellow Marigold Theme"),
            ("preview_without_json", "Preview Only Haldi Incomplete", "Yellow Marigold Theme"),
            ("ready_procedural", "Yellow Marigold Theme", "Preview Only Haldi Incomplete"),
        ]:
            resp = self.client.get(reverse("admin:studio_invitationtemplate_changelist"), {"readiness": flt})
            self.assertEqual(resp.status_code, 200)
            self.assertContains(resp, expected_title)
            self.assertNotContains(resp, excluded_title)

        # API template list includes readiness metadata
        api_resp = self.client.get(reverse("api_templates"), {"category": "haldi"})
        self.assertEqual(api_resp.status_code, 200)
        by_slug = {item["slug"]: item for item in api_resp.json()["results"]}
        self.assertFalse(by_slug["preview-only-haldi-incomplete"]["is_editor_ready"])
        self.assertFalse(by_slug["broken-asset-haldi"]["is_editor_ready"])
        self.assertTrue(by_slug["yellow-marigold-haldi"]["is_editor_ready"])

        # Audit command runs cleanly and reports preview-without-JSON templates
        out = io.StringIO()
        call_command("audit_templates", stdout=out)
        csv_text = out.getvalue()
        self.assertIn("Preview Only Haldi Incomplete", csv_text)
        self.assertIn("Broken Asset Haldi", csv_text)

    def test_elements_library_categories_subcategories_multilingual_search_and_admin(self):
        from .models import DesignCategory, DesignSubcategory

        # 1. Verify all 10 primary categories and 122 subcategories exist
        expected_cats = [
            "floral", "wedding", "haldi-mehndi", "baby-kids", "indian-traditional",
            "decorations", "nature", "frames-borders", "shapes", "party-celebration",
        ]
        for slug in expected_cats:
            self.assertTrue(DesignCategory.objects.filter(slug=slug, is_primary=True, is_active=True).exists(), slug)
        self.assertEqual(DesignSubcategory.objects.filter(is_active=True).count(), 122)

        # 2. Verify smart multilingual search examples from Section 3
        search_expectations = [
            ("Flower", ["Rose", "Lotus", "Marigold"]),
            ("Baby", ["Sleeping Baby", "Cradle", "Hammock", "Teddy Bear"]),
            ("Mehndi", ["Mehndi", "Henna"]),
            ("Mandap", ["Mandap", "Stage"]),
            ("Cradle", ["Cradle", "Hammock", "Sleeping Baby"]),
            ("પુષ્પ", ["Rose", "Lotus", "Marigold"]),
            ("ફૂલ", ["Rose", "Lotus", "Marigold"]),
            ("झूला", ["Cradle", "Hammock"]),
        ]
        for query, expected_terms in search_expectations:
            resp = self.client.get(reverse("api_assets"), {"type": "library", "q": query, "per_page": 60})
            self.assertEqual(resp.status_code, 200)
            names = [r["name"] for r in resp.json()["results"]]
            self.assertTrue(
                any(any(term.lower() in n.lower() for term in expected_terms) for n in names),
                f"Query {query!r} returned {names}",
            )

        # 3. Verify category + subcategory filtering returns subcategories list
        r_floral = self.client.get(reverse("api_assets"), {"type": "library", "category": "floral"})
        self.assertEqual(r_floral.status_code, 200)
        floral_json = r_floral.json()
        self.assertEqual(len(floral_json["subcategories"]), 15)
        r_rose = self.client.get(
            reverse("api_assets"),
            {"type": "library", "category": "floral", "subcategory": "floral-rose"},
        )
        self.assertEqual(r_rose.status_code, 200)
        self.assertTrue(any("Rose" in item["name"] for item in r_rose.json()["results"]))

        # 4. Admin creates new category, subcategory, and element -> immediately searchable in editor API
        admin_user = get_user_model().objects.create_superuser(
            username="admin_elements", email="elements@inviteora.test", password="AdminPassword123!"
        )
        self.client.force_login(admin_user)
        new_cat = DesignCategory.objects.create(name="Royal Crests", icon="👑", is_primary=True, is_active=True)
        new_sub = DesignSubcategory.objects.create(category=new_cat, name="Monogram Shields", is_active=True)

        png_buf = io.BytesIO()
        Image.new("RGBA", (140, 140), (200, 157, 84, 255)).save(png_buf, format="PNG")
        png_file = SimpleUploadedFile("royal_crest.png", png_buf.getvalue(), content_type="image/png")

        r_add = self.client.post(
            reverse("admin:studio_designasset_add"),
            data={
                "name": "Custom Royal Monogram Crest",
                "slug": "custom-royal-monogram-crest",
                "asset_type": "element",
                "category": new_cat.id,
                "subcategory": new_sub.id,
                "description": "Custom uploaded transparent PNG crest",
                "alt_names": "family crest, coat of arms",
                "search_keywords": "monogram crest crown",
                "gujarati_keywords": "શાહી તાજ",
                "hindi_keywords": "शाही मुकुट",
                "tags_text": "crest, crown, royal",
                "default_color": "#c89d54",
                "file": png_file,
                "is_active": "on",
                "is_featured": "on",
                "sort_order": 1,
            },
            follow=True,
        )
        self.assertEqual(r_add.status_code, 200)
        created = DesignAsset.objects.get(slug="custom-royal-monogram-crest")
        self.assertTrue(created.is_featured)
        self.assertFalse(created.is_vector)

        # Immediately searchable via Gujarati keyword, Hindi keyword, and new category without editing JS
        for q_val in ("શાહી તાજ", "शाही मुकुट", "coat of arms"):
            r_search = self.client.get(reverse("api_assets"), {"type": "library", "q": q_val})
            self.assertEqual(r_search.status_code, 200)
            self.assertEqual(r_search.json()["results"][0]["slug"], "custom-royal-monogram-crest")

        r_newcat = self.client.get(reverse("api_assets"), {"type": "library", "category": new_cat.slug})
        self.assertTrue(any(c["slug"] == new_cat.slug for c in r_newcat.json()["categories"]))
        self.assertEqual(r_newcat.json()["results"][0]["slug"], "custom-royal-monogram-crest")


class VideoInvitationStudioTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)
        sync_video_seed_data(force=True, render_previews=False)

    def test_video_gallery_categories_and_admin_template_creation(self):
        # 1. Verify all 13 required categories appear on Video Template Gallery
        r_gal = self.client.get(reverse("video_template_gallery"))
        self.assertEqual(r_gal.status_code, 200)
        for cat_name, _, _, _, _ in VIDEO_CATEGORIES:
            self.assertContains(r_gal, cat_name)

        # 2. Admin creates a new VideoTemplate via Django Admin -> immediately appears in Gallery & opens in Studio
        admin_user = get_user_model().objects.create_superuser(
            username="vid_admin", email="vadmin@inviteora.test", password="AdminPassword123!"
        )
        self.client.force_login(admin_user)
        wedding_cat = Category.objects.get(slug="wedding")
        curated_audio = VideoAudio.objects.filter(is_curated=True).first()

        r_add = self.client.post(
            reverse("admin:studio_videotemplate_add"),
            data={
                "title": "Admin Royal Palace Video",
                "slug": "admin-royal-palace-video",
                "category": wedding_cat.id,
                "subtitle": "9:16 Luxury Video Invite",
                "description": "Created in Django Admin",
                "aspect_ratio": "9:16",
                "duration": "6.0",
                "default_music": curated_audio.id if curated_audio else "",
                "theme_color": "#580c16",
                "accent_color": "#e5be73",
                "text_color": "#fff8eb",
                "editable_fields": json.dumps({
                    "top_blessing": "|| SHRI GANESHAYA NAMAH ||",
                    "host_names": "Vikram & Naina",
                    "event_date": "10 December 2026",
                    "venue": "Umaid Bhawan Palace",
                }),
                "animation_settings": json.dumps({"effect_type": "golden_particles", "effect_speed": 1.0}),
                "display_order": 1,
                "is_active": "on",
                "is_featured": "on",
                "scenes-TOTAL_FORMS": "0",
                "scenes-INITIAL_FORMS": "0",
                "scenes-MIN_NUM_FORMS": "0",
                "scenes-MAX_NUM_FORMS": "1000",
            },
            follow=True,
        )
        self.assertEqual(r_add.status_code, 200)
        tpl = VideoTemplate.objects.get(slug="admin-royal-palace-video")
        self.assertTrue(tpl.scenes.exists())
        self.assertTrue(bool(tpl.preview_video))

        # Appears in Video Template Gallery with video preview
        r_gal2 = self.client.get(reverse("video_template_gallery"))
        self.assertContains(r_gal2, "Admin Royal Palace Video")
        self.assertContains(r_gal2, tpl.preview_video.url)

        # Opens in Video Studio
        r_studio = self.client.get(reverse("video_studio_template", kwargs={"slug": tpl.slug}))
        self.assertEqual(r_studio.status_code, 200)
        self.assertContains(r_studio, "Vikram &amp; Naina" if False else "Vikram")

    def test_video_project_save_audio_upload_and_real_mp4_export(self):
        user = get_user_model().objects.create_user(username="viduser", password="SafePassword123!")
        self.client.force_login(user)

        # 1. Upload custom WAV music track
        wav_bytes = generate_synthesized_music_wav(mood="celebration", duration=4.0)
        wav_file = SimpleUploadedFile("my_theme.wav", wav_bytes, content_type="audio/wav")
        r_aud = self.client.post(reverse("api_video_audio"), {"file": wav_file, "title": "My Custom Theme"})
        self.assertEqual(r_aud.status_code, 201)
        aud_json = r_aud.json()["audio"]

        # 2. Save VideoProject with edited scenes + audio track
        scenes = [
            {
                "name": "Scene 1",
                "duration": 2.0,
                "background_type": "gradient",
                "background_color": "#580c16",
                "background_secondary_color": "#240409",
                "effect_type": "golden_particles",
                "elements": [
                    {
                        "id": "t1",
                        "type": "text",
                        "layerName": "Couple",
                        "text": "Karan & Rhea",
                        "x": 540,
                        "y": 900,
                        "width": 800,
                        "height": 140,
                        "fontFamily": "Playfair Display",
                        "fontSize": 72,
                        "color": "#fff8eb",
                        "animation": {"type": "fade_in", "duration": 0.6, "speed": 1.0},
                    }
                ],
            }
        ]
        audio_tracks = [
            {
                "id": "aud_1",
                "audioId": aud_json["id"],
                "title": aud_json["title"],
                "url": aud_json["url"],
                "startTime": 0.0,
                "trimStart": 0.0,
                "trimEnd": 2.0,
                "volume": 0.85,
                "fadeIn": 0.3,
                "fadeOut": 0.4,
            }
        ]
        r_save = self.client.post(
            reverse("api_video_project_save"),
            data=json.dumps({
                "title": "Karan & Rhea Video Invite",
                "aspect_ratio": "9:16",
                "scenes": scenes,
                "audio_tracks": audio_tracks,
            }),
            content_type="application/json",
        )
        self.assertEqual(r_save.status_code, 200)
        proj_id = r_save.json()["project_id"]
        self.assertEqual(VideoProject.objects.filter(pk=proj_id, user=user).count(), 1)

        # 3. Export real playable MP4 via server renderer & verify video + audio streams with FFmpeg
        r_exp = self.client.post(
            reverse("api_video_export_server"),
            data=json.dumps({
                "project_id": proj_id,
                "resolution": "720p",
                "aspect_ratio": "9:16",
                "fps": 12,
            }),
            content_type="application/json",
        )
        self.assertEqual(r_exp.status_code, 200)
        exp_data = r_exp.json()
        self.assertEqual(exp_data["status"], "completed")
        self.assertGreater(exp_data["file_size"], 2000)

        exp_obj = VideoExport.objects.get(pk=exp_data["export_id"])
        probe = probe_video_metadata(exp_obj.video_file.path)
        self.assertTrue(probe["has_video"])
        self.assertTrue(probe["has_audio"])
        self.assertTrue(probe["has_h264"])

        # Download endpoint streams valid MP4 bytes
        r_dl = self.client.get(exp_data["download_url"])
        self.assertEqual(r_dl.status_code, 200)
        self.assertEqual(r_dl["Content-Type"], "video/mp4")
        content = b"".join(r_dl.streaming_content)
        self.assertIn(b"ftyp", content[:64])

    def test_video_scene_meta_mask_crop_fit_and_new_animations_render(self):
        from .video_renderer import render_scenes_to_mp4

        user = get_user_model().objects.create_user(username="viduser2", password="SafePassword123!")
        self.client.force_login(user)

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(
                MEDIA_ROOT=tmp_media,
                MEDIA_URL="/media/",
                STORAGES={
                    "default": {
                        "BACKEND": "django.core.files.storage.FileSystemStorage",
                        "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                    },
                    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
                },
            ):
                # Create a transparent RGBA PNG background + opaque PNG photo layer
                bg_buf = io.BytesIO()
                bg_img = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
                Image.new("RGBA", (180, 180), (212, 160, 23, 220)).save(bg_buf, format="PNG")
                bg_img.paste((212, 160, 23, 230), (60, 60, 240, 240))
                bg_out = io.BytesIO()
                bg_img.save(bg_out, format="PNG")

                photo_buf = io.BytesIO()
                Image.new("RGB", (320, 240), "#9b1c2e").save(photo_buf, format="PNG")

                r_bg_up = self.client.post(
                    reverse("api_video_upload_media"),
                    {"file": SimpleUploadedFile("bg_trans.png", bg_out.getvalue(), content_type="image/png")},
                )
                self.assertEqual(r_bg_up.status_code, 201)
                bg_url = r_bg_up.json()["asset"]["file_url"]

                r_ph_up = self.client.post(
                    reverse("api_video_upload_media"),
                    {"file": SimpleUploadedFile("photo.png", photo_buf.getvalue(), content_type="image/png")},
                )
                self.assertEqual(r_ph_up.status_code, 201)
                ph_url = r_ph_up.json()["asset"]["file_url"]

                scenes = [
                    {
                        "name": "Masked Scene",
                        "duration": 2.0,
                        "background_type": "image",
                        "background_url": bg_url,
                        "background_color": "#fbf6ee",
                        "background_secondary_color": "#e7d6ba",
                        "background_fit": "contain",
                        "background_transparent": False,
                        "background_muted": True,
                        "background_volume": 0.4,
                        "background_loop": True,
                        "effect_type": "fireworks",
                        "effect_speed": 1.2,
                        "effect_intensity": 1.0,
                        "elements": [
                            {
                                "id": "img1",
                                "type": "image",
                                "src": ph_url,
                                "x": 360,
                                "y": 540,
                                "width": 280,
                                "height": 280,
                                "maskShape": "heart",
                                "cropZoom": 1.4,
                                "cropX": 0.6,
                                "cropY": 0.4,
                                "animation": {"type": "bounce", "duration": 0.7, "speed": 1.0},
                            },
                            {
                                "id": "txt1",
                                "type": "text",
                                "text": "Rahul & Priya",
                                "x": 360,
                                "y": 900,
                                "width": 520,
                                "height": 110,
                                "fontFamily": "Playfair Display",
                                "fontStyle": "italic",
                                "fontSize": 52,
                                "color": "#580c16",
                                "animation": {"type": "slide_down", "duration": 0.6, "speed": 1.0},
                            },
                        ],
                    }
                ]
                r_save = self.client.post(
                    reverse("api_video_project_save"),
                    data=json.dumps({
                        "title": "Scene Meta Persistence Test",
                        "aspect_ratio": "9:16",
                        "scenes": scenes,
                        "audio_tracks": [],
                    }),
                    content_type="application/json",
                )
                self.assertEqual(r_save.status_code, 200)
                proj_id = r_save.json()["project_id"]

                # Reload project view and verify scene_meta round-trips into boot JSON
                r_proj = self.client.get(reverse("video_project_edit", kwargs={"pk": proj_id}))
                self.assertEqual(r_proj.status_code, 200)
                m = re.search(r'<script id="video-boot-data" type="application/json">(.*?)</script>', r_proj.content.decode("utf-8"), re.S)
                self.assertIsNotNone(m)
                boot = json.loads(m.group(1))
                loaded_sc = boot["scenes"][0]
                self.assertEqual(loaded_sc["background_fit"], "contain")
                self.assertEqual(loaded_sc["background_muted"], True)
                self.assertAlmostEqual(float(loaded_sc["background_volume"]), 0.4, places=2)

                # Render short MP4 and confirm valid stream
                mp4_out = os.path.join(tmp_media, "meta_test_out.mp4")
                render_scenes_to_mp4(scenes, 540, 960, mp4_out, audio_tracks=[], fps=8)
                probe = probe_video_metadata(mp4_out)
                self.assertTrue(probe["has_video"])
                self.assertTrue(probe["has_h264"])


class AdminVideoAssetGalleryWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)
        sync_video_seed_data(force=True, render_previews=False)

    def test_admin_uploaded_video_asset_appears_in_gallery_filters_and_studio(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(
                MEDIA_ROOT=tmp_media,
                MEDIA_URL="/media/",
                STORAGES={
                    "default": {
                        "BACKEND": "django.core.files.storage.FileSystemStorage",
                        "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                    },
                    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
                },
            ):
                User = get_user_model()
                admin_user = User.objects.create_superuser("vadmin", "va@example.com", "pass123456")
                self.client.force_login(admin_user)

                mp4_bytes, png_bytes = generate_sample_video_clip_mp4(kind="marigold_glow", width=360, height=640, duration=3.0, fps=10)
                vid_file = SimpleUploadedFile("custom_haldi_bg.mp4", mp4_bytes, content_type="video/mp4")
                thumb_file = SimpleUploadedFile("custom_haldi_thumb.png", png_bytes, content_type="image/png")

                resp = self.client.post(
                    reverse("admin:studio_videoasset_add"),
                    data={
                        "name": "Custom Marigold Haldi Reel",
                        "slug": "custom-marigold-haldi-reel",
                        "asset_type": "video",
                        "category": "haldi",
                        "file": vid_file,
                        "thumbnail": thumb_file,
                        "duration": "5.0",
                        "width": "0",
                        "height": "0",
                        "metadata": "{}",
                        "is_active": "on",
                    },
                    follow=True,
                )
                self.assertEqual(resp.status_code, 200)
                asset = VideoAsset.objects.get(slug="custom-marigold-haldi-reel")
                self.assertTrue(asset.is_active)
                self.assertEqual(asset.width, 360)
                self.assertEqual(asset.height, 640)

                # Also add a category='general' active animated asset to verify 'Other' bucket
                img_file = SimpleUploadedFile("frame_anim.png", png_bytes, content_type="image/png")
                other_asset = VideoAsset.objects.create(
                    name="General Festivity Element",
                    slug="general-festivity-element",
                    asset_type="animated_element",
                    category="general",
                    file=img_file,
                    thumbnail=SimpleUploadedFile("frame_anim_t.png", png_bytes, content_type="image/png"),
                    is_active=True,
                )

                # Gallery unfiltered contains uploaded VideoAsset cards & media URLs
                r_all = self.client.get(reverse("video_template_gallery"))
                self.assertEqual(r_all.status_code, 200)
                self.assertContains(r_all, "Custom Marigold Haldi Reel")
                self.assertContains(r_all, asset.file.url)
                self.assertContains(r_all, asset.thumbnail.url)
                self.assertContains(r_all, "General Festivity Element")
                self.assertContains(r_all, "?category=other")

                # Filtered by Haldi shows haldi asset & excludes General Festivity Element
                r_haldi = self.client.get(reverse("video_template_gallery") + "?category=haldi")
                self.assertEqual(r_haldi.status_code, 200)
                self.assertContains(r_haldi, "Custom Marigold Haldi Reel")
                self.assertNotContains(r_haldi, "General Festivity Element")

                # Filtered by Other shows general asset
                r_other = self.client.get(reverse("video_template_gallery") + "?category=other")
                self.assertEqual(r_other.status_code, 200)
                self.assertContains(r_other, "General Festivity Element")
                self.assertNotContains(r_other, "Custom Marigold Haldi Reel")

                # API /api/video/templates/ returns both asset items and detail endpoint returns usable scene
                r_api = self.client.get(reverse("api_video_templates") + "?category=haldi")
                self.assertEqual(r_api.status_code, 200)
                slugs = [it["slug"] for it in r_api.json()["results"]]
                self.assertIn("custom-marigold-haldi-reel", slugs)

                r_detail = self.client.get(reverse("api_video_template_detail", kwargs={"slug": "custom-marigold-haldi-reel"}))
                self.assertEqual(r_detail.status_code, 200)
                tpl_payload = r_detail.json()["template"]
                self.assertEqual(tpl_payload["scenes"][0]["background_type"], "video")
                self.assertEqual(tpl_payload["scenes"][0]["background_url"], asset.file.url)

                # Clicking Use This Template opens Video Studio preloaded with the asset (video & animated_element)
                r_st1 = self.client.get(reverse("video_studio_asset", kwargs={"asset_slug": asset.slug}))
                self.assertEqual(r_st1.status_code, 200)
                self.assertContains(r_st1, asset.file.url)

                r_st2 = self.client.get(reverse("video_studio_asset", kwargs={"asset_slug": other_asset.slug}))
                self.assertEqual(r_st2.status_code, 200)
                self.assertContains(r_st2, other_asset.file.url)

                # Inactive asset disappears cleanly
                asset.is_active = False
                asset.save(update_fields=["is_active"])
                r_after = self.client.get(reverse("video_template_gallery") + "?category=haldi")
                self.assertNotContains(r_after, "Custom Marigold Haldi Reel")


class TemplateReconstructionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)

    def test_admin_auto_generate_design_json_from_uploaded_background(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(
                MEDIA_ROOT=tmp_media,
                MEDIA_URL="/media/",
                STORAGES={
                    "default": {
                        "BACKEND": "django.core.files.storage.FileSystemStorage",
                        "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                    },
                    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
                },
            ):
                admin_user = get_user_model().objects.create_superuser("tpl_builder_admin", "tb@example.com", "AdminPass123!")
                self.client.force_login(admin_user)
                wed_cat, _ = Category.objects.get_or_create(slug="wedding", defaults={"name": "Wedding"})

                buf = io.BytesIO()
                invitation = Image.new("RGB", (736, 1104), "#f5ebd8")
                from PIL import ImageDraw, ImageFont

                draw = ImageDraw.Draw(invitation)
                draw.text((120, 240), "SOUTH INDIAN WEDDING", fill="#581c1c", font=ImageFont.load_default(size=34))
                draw.text((220, 420), "Aarav and Meera", fill="#854d0e", font=ImageFont.load_default(size=30))
                invitation.save(buf, format="JPEG")
                image_bytes = buf.getvalue()
                prev_file = SimpleUploadedFile("south_indian_wedding.jpg", image_bytes, content_type="image/jpeg")

                resp = self.client.post(
                    reverse("admin:studio_invitationtemplate_add"),
                    data={
                        "title": "South Indian Temple Wedding",
                        "slug": "south-indian-temple-wedding",
                        "category": wed_cat.id,
                        "subtitle": "Wedding Invite",
                        "canvas_width": 500,
                        "canvas_height": 700,
                        "orientation": "portrait",
                        "auto_generate_design_json": "on",
                        "canvas_json": "{}",
                        "theme_color": "#ead9c5",
                        "secondary_color": "#fffaf2",
                        "accent_color": "#c89d54",
                        "text_color": "#49382f",
                        "font_family": "DM Sans",
                        "heading_font": "Playfair Display",
                        "script_font": "Great Vibes",
                        "layout_style": "mughal-arch",
                        "motif_key": "ganesh-mandala",
                        "texture_style": "silk",
                        "palette_name": "Ivory & Champagne Gold",
                        "default_data": "{}",
                        "display_order": 0,
                        "is_active": "on",
                        "preview_image": prev_file,
                    },
                    follow=True,
                )
                self.assertEqual(resp.status_code, 200)
                tpl = InvitationTemplate.objects.get(slug="south-indian-temple-wedding")
                self.assertTrue(tpl.has_editable_design_json())
                self.assertTrue(tpl.has_available_assets())
                self.assertTrue(tpl.is_editor_ready())
                self.assertEqual(tpl.canvas_width, 736)
                self.assertEqual(tpl.canvas_height, 1104)
                self.assertEqual(tpl.canvas_json["objects"][0]["type"], "image")
                textbox_layers = [
                    obj for obj in tpl.canvas_json["objects"]
                    if obj.get("type") in {"textbox", "i-text", "text"}
                ]
                self.assertTrue(textbox_layers)
                from .ocr_service import detect_image_text_regions

                ocr_result = detect_image_text_regions(image_bytes, category_slug="wedding")
                if ocr_result.get("ocr_available"):
                    self.assertTrue(any(obj.get("ocrRegionId") for obj in textbox_layers))
                    self.assertTrue(tpl.default_data.get("clean_background_applied"))
                    self.assertFalse(any(obj.get("isTextCoverPatch") for obj in tpl.canvas_json["objects"]))
                else:
                    self.assertGreaterEqual(len(tpl.canvas_json.get("objects", [])), 8)

                r_api = self.client.get(reverse("api_template_detail", kwargs={"slug": tpl.slug}))
                self.assertEqual(r_api.status_code, 200)
                payload = r_api.json()["template"]
                self.assertTrue(payload["has_design_json"])
                self.assertEqual(
                    len(payload["canvas_json"]["objects"]),
                    len(tpl.canvas_json["objects"]),
                )

                editable_text = next(obj for obj in textbox_layers if obj.get("selectable", True))
                editable_text["text"] = "Edited Wedding Invitation"
                save_response = self.client.post(
                    reverse("api_design_save"),
                    data=json.dumps({
                        "title": "Edited South Indian Wedding",
                        "width": tpl.canvas_width,
                        "height": tpl.canvas_height,
                        "legacy_template_slug": tpl.slug,
                        "pages": [{
                            "page_number": 1,
                            "name": "Page 1",
                            "background_color": tpl.canvas_json.get("background", "#ffffff"),
                            "canvas_json": tpl.canvas_json,
                        }],
                    }),
                    content_type="application/json",
                )
                self.assertEqual(save_response.status_code, 200)
                design_id = save_response.json()["design_id"]
                design = Design.objects.get(pk=design_id)
                saved_objects = design.pages.get(page_number=1).canvas_json["objects"]
                self.assertTrue(any(
                    obj.get("text") == "Edited Wedding Invitation"
                    for obj in saved_objects
                    if obj.get("type") in {"textbox", "i-text", "text"}
                ))
                reopened = self.client.get(reverse("studio_edit_design", kwargs={"pk": design_id}))
                self.assertEqual(reopened.status_code, 200)
                self.assertContains(reopened, "Edited Wedding Invitation")

                export_image = Image.new("RGB", (120, 180), "#ffffff")
                export_buffer = io.BytesIO()
                export_image.save(export_buffer, format="PNG")
                export_response = self.client.post(
                    reverse("export_pdf"),
                    data=json.dumps({
                        "image_data": "data:image/png;base64," + base64.b64encode(export_buffer.getvalue()).decode("ascii"),
                        "filename": "edited-wedding.pdf",
                    }),
                    content_type="application/json",
                )
                self.assertEqual(export_response.status_code, 200)
                self.assertEqual(export_response["Content-Type"], "application/pdf")
                self.assertTrue(export_response.content.startswith(b"%PDF-"))


class SmartTemplateManagementWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)

    def test_rule_based_category_detection_and_fallbacks(self):
        from .category_detector import detect_template_category

        cases = [
            ("wedding_royal.mp4", "", "wedding"),
            ("birthday_gold.mp4", "", "birthday"),
            ("baby_shower_pink.mp4", "", "baby-shower"),
            ("engagement_luxury.mp4", "", "engagement"),
            ("anniversary_love.mp4", "", "anniversary"),
            ("save_the_date_floral.mp4", "", "save-the-date"),
            ("griha_pravesh_home.mp4", "", "housewarming"),
            ("diwali_festival_gold.mp4", "", "festival"),
            ("corporate_business_launch.mp4", "", "business-invitation"),
            ("dinner_invitation_card.mp4", "", "invitation"),
            ("abstract_sparkle_bg.mp4", "Abstract Shimmer", "other"),
        ]
        for fname, title, expected_slug in cases:
            res = detect_template_category(filename=fname, title=title)
            self.assertEqual(res.category_slug, expected_slug, f"Failed for {fname}: got {res.category_slug} ({res.reason})")

    def test_complete_admin_upload_bulk_frontend_and_video_studio_workflow(self):
        from django.contrib import admin as django_admin
        from django.contrib.auth.models import Group
        from .models import DesignVersion, UserFavorite

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(
                MEDIA_ROOT=tmp_media,
                MEDIA_URL="/media/",
                STORAGES={
                    "default": {
                        "BACKEND": "django.core.files.storage.FileSystemStorage",
                        "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                    },
                    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
                },
            ):
                admin_user = get_user_model().objects.create_superuser(
                    "smart_admin", "smartadmin@inviteora.test", "AdminPass123!"
                )
                self.client.force_login(admin_user)

                # 1. Open simplified Django Admin Dashboard & verify duplicate menus removed
                self.assertFalse(django_admin.site.is_registered(DesignTemplate))
                self.assertFalse(django_admin.site.is_registered(UserFavorite))
                self.assertFalse(django_admin.site.is_registered(DesignVersion))
                self.assertFalse(django_admin.site.is_registered(VideoScene))
                self.assertFalse(django_admin.site.is_registered(Group))

                r_dash = self.client.get(reverse("admin:index"))
                self.assertEqual(r_dash.status_code, 200)
                self.assertContains(r_dash, "Template Management Dashboard")
                self.assertContains(r_dash, "Total Templates")
                self.assertContains(r_dash, "Published Templates")
                self.assertContains(r_dash, "Draft Templates")
                self.assertContains(r_dash, "Wedding Templates")
                self.assertContains(r_dash, "Birthday Templates")
                self.assertContains(r_dash, "Engagement Templates")
                self.assertContains(r_dash, "Baby Shower Templates")
                self.assertContains(r_dash, "Recently Uploaded Templates")

                # Verify Media Library & Site Settings admin pages load cleanly
                self.assertEqual(self.client.get(reverse("admin:admin_media_library")).status_code, 200)
                self.assertEqual(self.client.get(reverse("admin:admin_site_settings")).status_code, 200)

                # Generate distinct real MP4 clips so duplicate-hash guard treats each as unique
                mp4_wed, _ = generate_sample_video_clip_mp4("royal_velvet", width=360, height=640, duration=2.0, fps=10)
                mp4_bday, _ = generate_sample_video_clip_mp4("party_confetti", width=360, height=640, duration=2.0, fps=10)
                mp4_eng, _ = generate_sample_video_clip_mp4("golden_bokeh", width=360, height=640, duration=2.0, fps=10)
                mp4_draft, _ = generate_sample_video_clip_mp4("marigold_glow", width=360, height=640, duration=2.0, fps=10)

                # 2. Upload wedding_royal.mp4 via Central Upload -> auto-detect Wedding + thumbnail + duration
                wed_file = SimpleUploadedFile("wedding_royal.mp4", mp4_wed, content_type="video/mp4")
                r_up_wed = self.client.post(
                    reverse("admin:admin_template_upload"),
                    data={
                        "title": "Wedding Royal",
                        "template_type": "video",
                        "category": "auto",
                        "description": "Royal crimson wedding video",
                        "status": "published",
                        "template_video": wed_file,
                    },
                    follow=True,
                )
                self.assertEqual(r_up_wed.status_code, 200)
                wed_tpl = VideoTemplate.objects.get(title="Wedding Royal")
                self.assertEqual(wed_tpl.category.slug, "wedding")
                self.assertTrue(wed_tpl.is_active)
                self.assertTrue(bool(wed_tpl.preview_video))
                self.assertTrue(bool(wed_tpl.thumbnail))
                self.assertGreaterEqual(wed_tpl.duration, 1.5)
                self.assertEqual(wed_tpl.aspect_ratio, "9:16")
                self.assertGreaterEqual(wed_tpl.scenes.count(), 1)
                sc1 = wed_tpl.scenes.first()
                self.assertEqual(sc1.background_type, "video")
                self.assertEqual(sc1.background_url, wed_tpl.preview_video.url)
                self.assertGreaterEqual(len(sc1.elements_json), 2)

                # 3. Upload birthday_gold.mp4 -> auto-detect Birthday
                bday_file = SimpleUploadedFile("birthday_gold.mp4", mp4_bday, content_type="video/mp4")
                r_up_bday = self.client.post(
                    reverse("admin:admin_template_upload"),
                    data={
                        "title": "Birthday Gold",
                        "template_type": "video",
                        "category": "auto",
                        "status": "published",
                        "template_video": bday_file,
                    },
                    follow=True,
                )
                self.assertEqual(r_up_bday.status_code, 200)
                bday_tpl = VideoTemplate.objects.get(title="Birthday Gold")
                self.assertEqual(bday_tpl.category.slug, "birthday")
                self.assertTrue(bool(bday_tpl.thumbnail))

                # 4. Upload Image template with auto-detected category + thumbnail + DesignTemplate sync
                img_buf = io.BytesIO()
                Image.new("RGB", (600, 840), (245, 220, 230)).save(img_buf, format="PNG")
                baby_img = SimpleUploadedFile("baby_shower_pink.png", img_buf.getvalue(), content_type="image/png")
                r_up_img = self.client.post(
                    reverse("admin:admin_template_upload"),
                    data={
                        "title": "",
                        "template_type": "image",
                        "category": "auto",
                        "status": "published",
                        "preview_image": baby_img,
                    },
                    follow=True,
                )
                self.assertEqual(r_up_img.status_code, 200)
                img_tpl = InvitationTemplate.objects.get(title="Baby Shower Pink")
                self.assertEqual(img_tpl.category.slug, "baby-shower")
                self.assertTrue(bool(img_tpl.thumbnail_image))
                self.assertTrue(img_tpl.is_editor_ready())
                self.assertTrue(DesignTemplate.objects.filter(legacy_template=img_tpl).exists())

                # 5. Bulk Upload multiple files together including 1 invalid file -> valid ones succeed!
                eng_file = SimpleUploadedFile("engagement_luxury.mp4", mp4_eng, content_type="video/mp4")
                anniv_buf = io.BytesIO()
                Image.new("RGB", (640, 640), (250, 235, 210)).save(anniv_buf, format="PNG")
                anniv_img = SimpleUploadedFile("anniversary_love.png", anniv_buf.getvalue(), content_type="image/png")
                bad_file = SimpleUploadedFile("broken_readme.txt", b"not a template", content_type="text/plain")

                r_bulk = self.client.post(
                    reverse("admin:admin_template_bulk_upload"),
                    data={
                        "template_type": "auto",
                        "category": "auto",
                        "status": "published",
                        "files": [eng_file, anniv_img, bad_file],
                    },
                    follow=True,
                )
                self.assertEqual(r_bulk.status_code, 200)
                eng_tpl = VideoTemplate.objects.get(title="Engagement Luxury")
                self.assertEqual(eng_tpl.category.slug, "engagement")
                anniv_tpl = InvitationTemplate.objects.get(title="Anniversary Love")
                self.assertEqual(anniv_tpl.category.slug, "anniversary")
                self.assertContains(r_bulk, "Unsupported file format")

                # Verify per-item AJAX bulk upload endpoint also works & respects draft status
                draft_file = SimpleUploadedFile("diwali_draft_invite.mp4", mp4_draft, content_type="video/mp4")
                r_bulk_item = self.client.post(
                    reverse("admin:admin_template_bulk_upload_item"),
                    data={
                        "file": draft_file,
                        "template_type": "video",
                        "category": "auto",
                        "status": "draft",
                    },
                )
                self.assertEqual(r_bulk_item.status_code, 200)
                self.assertTrue(r_bulk_item.json()["ok"])
                self.assertEqual(r_bulk_item.json()["category_slug"], "festival")

                # 6. Verify frontend synchronization: Published visible, Draft hidden
                r_gal_wed = self.client.get(reverse("video_template_gallery"), {"category": "wedding"})
                self.assertContains(r_gal_wed, "Wedding Royal")
                r_gal_bday = self.client.get(reverse("video_template_gallery"), {"category": "birthday"})
                self.assertContains(r_gal_bday, "Birthday Gold")
                r_gal_fest = self.client.get(reverse("video_template_gallery"), {"category": "festival"})
                self.assertNotContains(r_gal_fest, "Diwali Draft Invite")
                r_cat_baby = self.client.get(reverse("category_detail", kwargs={"slug": "baby-shower"}))
                self.assertContains(r_cat_baby, "Baby Shower Pink")

                # Publish draft via quick action -> now visible on frontend
                draft_vt = VideoTemplate.objects.get(title="Diwali Draft Invite")
                self.client.post(
                    reverse("admin:admin_template_quick_action"),
                    data={"action": "toggle_publish", "single_uid": f"video:{draft_vt.pk}", "next": reverse("admin:admin_templates_hub")},
                )
                draft_vt.refresh_from_db()
                self.assertTrue(draft_vt.is_active)
                self.assertContains(
                    self.client.get(reverse("video_template_gallery"), {"category": "festival"}),
                    "Diwali Draft Invite",
                )

                # 7. Open uploaded template in Video Studio, edit text & images, save project, export MP4
                r_vs = self.client.get(reverse("video_studio_template", kwargs={"slug": wed_tpl.slug}))
                self.assertEqual(r_vs.status_code, 200)
                self.assertContains(r_vs, wed_tpl.preview_video.url)

                r_vs_api = self.client.get(reverse("api_video_template_detail", kwargs={"slug": wed_tpl.slug}))
                self.assertEqual(r_vs_api.status_code, 200)
                tpl_payload = r_vs_api.json()["template"]
                scenes = tpl_payload["scenes"]
                self.assertEqual(scenes[0]["background_type"], "video")

                # Add a custom overlay image file into tmp_media and edit text + image layer
                overlay_buf = io.BytesIO()
                Image.new("RGBA", (120, 120), (212, 175, 55, 220)).save(overlay_buf, format="PNG")
                up_img = SimpleUploadedFile("crest_overlay.png", overlay_buf.getvalue(), content_type="image/png")
                r_up_asset = self.client.post(reverse("api_video_upload_media"), {"file": up_img, "title": "Crest"})
                self.assertEqual(r_up_asset.status_code, 201)
                overlay_url = r_up_asset.json()["asset"]["file_url"]

                scenes[0]["elements"][0]["text"] = "Rohan & Kavya Wedding"
                scenes[0]["elements"].append({
                    "id": "edited_img_1",
                    "type": "image",
                    "layerName": "Crest Overlay",
                    "src": overlay_url,
                    "x": 540,
                    "y": 320,
                    "width": 180,
                    "height": 180,
                    "opacity": 1.0,
                    "startTime": 0.0,
                    "endTime": 2.0,
                    "animation": {"type": "fade_in", "duration": 0.5, "speed": 1.0},
                })

                r_save_proj = self.client.post(
                    reverse("api_video_project_save"),
                    data=json.dumps({
                        "title": "Edited Wedding Royal Project",
                        "template_slug": wed_tpl.slug,
                        "aspect_ratio": tpl_payload["aspect_ratio"],
                        "scenes": scenes,
                        "audio_tracks": [],
                    }),
                    content_type="application/json",
                )
                self.assertEqual(r_save_proj.status_code, 200)
                proj_id = r_save_proj.json()["project_id"]

                r_exp = self.client.post(
                    reverse("api_video_export_server"),
                    data=json.dumps({
                        "project_id": proj_id,
                        "resolution": "720p",
                        "aspect_ratio": "9:16",
                        "fps": 10,
                    }),
                    content_type="application/json",
                )
                self.assertEqual(r_exp.status_code, 200, r_exp.content)
                exp_id = r_exp.json()["export_id"]
                exp_obj = VideoExport.objects.get(pk=exp_id)
                self.assertEqual(exp_obj.status, "completed")
                self.assertGreater(exp_obj.file_size, 1000)
                meta = probe_video_metadata(exp_obj.video_file.path)
                self.assertTrue(meta["has_video"])
                self.assertTrue(meta["has_h264"])

                # 8. Verify existing seeded templates still work
                r_home = self.client.get(reverse("home"))
                self.assertEqual(r_home.status_code, 200)
                r_existing_vs = self.client.get(reverse("video_studio_template", kwargs={"slug": "royal-crimson-mughal-wedding"}))
                self.assertEqual(r_existing_vs.status_code, 200)


class EditableTemplateAndOCRTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)

    def _make_invitation_card_png(self):
        from PIL import ImageDraw, ImageFont

        im = Image.new("RGB", (600, 840), "#fbf5ea")
        draw = ImageDraw.Draw(im)
        font_lg = ImageFont.load_default(size=36)
        font_md = ImageFont.load_default(size=24)
        draw.rectangle((24, 24, 576, 816), outline="#c89d54", width=4)
        draw.text((150, 120), "WEDDING INVITATION", fill="#854d0e", font=font_md)
        draw.text((220, 250), "Aarav", fill="#581c1c", font=font_lg)
        draw.text((275, 310), "AND", fill="#854d0e", font=font_md)
        draw.text((225, 360), "Sana", fill="#581c1c", font=font_lg)
        draw.text((170, 500), "15 MAY 2026", fill="#49382f", font=font_md)
        draw.text((160, 560), "Rambagh Palace, Jaipur", fill="#49382f", font=font_md)
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        return buf.getvalue()

    def test_flattened_upload_ocr_erase_extract_and_admin_builder_workflow(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(
                MEDIA_ROOT=tmp_media,
                MEDIA_URL="/media/",
                STORAGES={
                    "default": {
                        "BACKEND": "django.core.files.storage.FileSystemStorage",
                        "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                    },
                    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
                },
            ):
                admin_user = get_user_model().objects.create_superuser(
                    "builder_admin", "builder@inviteora.test", "AdminPass123!"
                )
                self.client.force_login(admin_user)

                # 1. Upload flattened PNG invitation with template_mode='flattened'
                card_bytes = self._make_invitation_card_png()
                card_file = SimpleUploadedFile("flattened_wedding_card.png", card_bytes, content_type="image/png")
                r_up = self.client.post(
                    reverse("admin:admin_template_upload"),
                    data={
                        "title": "Flattened Wedding Card",
                        "template_type": "image",
                        "template_mode": "flattened",
                        "category": "auto",
                        "status": "published",
                        "preview_image": card_file,
                    },
                    follow=True,
                )
                self.assertEqual(r_up.status_code, 200)
                tpl = InvitationTemplate.objects.get(title="Flattened Wedding Card")
                self.assertEqual(tpl.category.slug, "wedding")
                self.assertEqual(tpl.get_template_mode(), "editable")
                self.assertFalse(tpl.is_flattened_template())
                objs = tpl.canvas_json.get("objects", [])
                self.assertGreater(len(objs), 1)
                self.assertTrue(any(o.get("isFlattenedOriginal") for o in objs))
                self.assertTrue(any(o.get("type") == "textbox" for o in objs))
                if tpl.default_data.get("ocr_available"):
                    self.assertTrue(tpl.default_data.get("clean_background_applied"))
                    self.assertFalse(any(o.get("isTextCoverPatch") for o in objs))

                # 2. OCR detect API finds text regions on flattened image
                r_ocr = self.client.post(
                    reverse("api_ocr_detect"),
                    data=json.dumps({
                        "template_id": tpl.id,
                        "canvas_width": tpl.canvas_width,
                        "canvas_height": tpl.canvas_height,
                    }),
                    content_type="application/json",
                )
                self.assertEqual(r_ocr.status_code, 200)
                ocr_data = r_ocr.json()
                self.assertIn("regions", ocr_data)
                if ocr_data.get("ocr_available"):
                    joined = " ".join(r["text"] for r in ocr_data["regions"]).upper()
                    self.assertTrue("MAY" in joined or "WEDDING" in joined or "JAIPUR" in joined, joined)

                # 3. Non-destructive cover patch API returns valid PNG data URL without altering original file
                r_erase = self.client.post(
                    reverse("api_erase_regions"),
                    data=json.dumps({
                        "template_id": tpl.id,
                        "canvas_width": 600,
                        "canvas_height": 840,
                        "regions": [{"id": "r1", "x": 160, "y": 495, "width": 200, "height": 34, "mode": "inpaint"}],
                    }),
                    content_type="application/json",
                )
                self.assertEqual(r_erase.status_code, 200)
                patches = r_erase.json()["patches"]
                self.assertEqual(len(patches), 1)
                self.assertTrue(patches[0]["data_url"].startswith("data:image/png;base64,"))

                # 4. Extract photo/region API crops region cleanly with optional cover patch
                r_ext = self.client.post(
                    reverse("api_extract_region"),
                    data=json.dumps({
                        "template_id": tpl.id,
                        "canvas_width": 600,
                        "canvas_height": 840,
                        "x": 200,
                        "y": 240,
                        "width": 180,
                        "height": 180,
                        "shape": "circle",
                        "include_cover_patch": True,
                    }),
                    content_type="application/json",
                )
                self.assertEqual(r_ext.status_code, 200)
                ext_json = r_ext.json()
                self.assertTrue(ext_json["extracted_data_url"].startswith("data:image/png;base64,"))
                self.assertTrue(ext_json["cover_patch"]["data_url"].startswith("data:image/png;base64,"))

                # 5. Admin Editable Template Builder page loads & can convert/save template as editable
                r_builder = self.client.get(reverse("admin:admin_template_builder_edit", args=[tpl.id]))
                self.assertEqual(r_builder.status_code, 200)
                self.assertContains(r_builder, "Admin Template Builder")
                self.assertContains(r_builder, "cs-admin-builder-bar")

                converted_objects = [
                    {"type": "textbox", "layerName": "Invitation Heading", "text": "Wedding Invitation", "left": 300, "top": 120, "fontSize": 28, "fontFamily": "Playfair Display", "fill": "#854d0e", "styles": {}},
                    {"type": "textbox", "layerName": "Groom Name", "layerRole": "groom_name", "text": "Aarav", "left": 300, "top": 240, "fontSize": 42, "fontFamily": "Playfair Display", "fill": "#581c1c", "styles": {}},
                    {"type": "textbox", "layerName": "Bride Name", "layerRole": "bride_name", "text": "Sana", "left": 300, "top": 340, "fontSize": 42, "fontFamily": "Playfair Display", "fill": "#581c1c", "styles": {}},
                    {"type": "textbox", "layerName": "Wedding Date", "layerRole": "wedding_date", "text": "15 MAY 2026", "left": 300, "top": 490, "fontSize": 22, "fontFamily": "DM Sans", "fill": "#49382f", "styles": {}},
                    {"type": "textbox", "layerName": "Venue", "layerRole": "venue", "text": "Rambagh Palace, Jaipur", "left": 300, "top": 560, "fontSize": 20, "fontFamily": "DM Sans", "fill": "#49382f", "styles": {}},
                ]
                r_pub = self.client.post(
                    reverse("api_publish_template"),
                    data=json.dumps({
                        "template_id": tpl.id,
                        "template_mode": "editable",
                        "preserve_preview": True,
                        "title": "Converted Editable Wedding Card",
                        "category_slug": "wedding",
                        "width": 600,
                        "height": 840,
                        "approve_immediately": True,
                        "pages": [{"page_number": 1, "name": "Page 1", "background_color": "#fbf5ea", "canvas_json": {"version": "5.3.0", "background": "#fbf5ea", "objects": converted_objects}}],
                    }),
                    content_type="application/json",
                )
                self.assertEqual(r_pub.status_code, 200)
                tpl.refresh_from_db()
                self.assertEqual(tpl.get_template_mode(), "editable")
                self.assertEqual(len(tpl.canvas_json["objects"]), 5)
                self.assertTrue(bool(tpl.default_data.get("original_flattened_url")))

                # 6. User opens converted template, edits Groom/Bride/Date/Venue/Decor/Background, saves & reopens
                r_save = self.client.post(
                    reverse("api_design_save"),
                    data=json.dumps({
                        "title": "My Edited Wedding Invite",
                        "width": 600,
                        "height": 840,
                        "legacy_template_slug": tpl.slug,
                        "pages": [{
                            "page_number": 1,
                            "name": "Page 1",
                            "background_color": "#f3e8ff",
                            "canvas_json": {
                                "version": "5.3.0",
                                "background": "#f3e8ff",
                                "objects": [
                                    {"type": "textbox", "layerName": "Groom Name", "text": "Vivaan", "left": 300, "top": 240, "fontSize": 42, "fontFamily": "Cinzel", "fill": "#4c1d95", "styles": {}},
                                    {"type": "textbox", "layerName": "Bride Name", "text": "Meera", "left": 300, "top": 340, "fontSize": 42, "fontFamily": "Cinzel", "fill": "#4c1d95", "styles": {}},
                                    {"type": "textbox", "layerName": "Wedding Date", "text": "22 DECEMBER 2027", "left": 300, "top": 490, "fontSize": 22, "fontFamily": "DM Sans", "fill": "#3b0764", "styles": {}},
                                    {"type": "textbox", "layerName": "Venue", "text": "Umaid Bhawan Palace", "left": 300, "top": 560, "fontSize": 20, "fontFamily": "DM Sans", "fill": "#3b0764", "styles": {}},
                                ],
                            },
                        }],
                    }),
                    content_type="application/json",
                )
                self.assertEqual(r_save.status_code, 200)
                design_id = r_save.json()["design_id"]
                r_reopen = self.client.get(reverse("studio_edit_design", kwargs={"pk": design_id}))
                self.assertEqual(r_reopen.status_code, 200)
                self.assertContains(r_reopen, "Vivaan")
                self.assertContains(r_reopen, "Meera")
                self.assertContains(r_reopen, "22 DECEMBER 2027")
                self.assertContains(r_reopen, "Umaid Bhawan Palace")
                self.assertContains(r_reopen, "#f3e8ff")


class UniversalAutomaticTemplateSystemTests(TestCase):
    def setUp(self):
        from .category_detector import ensure_supported_categories

        ensure_supported_categories()
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)

    def _render_card_bytes(self, fmt="JPEG", bg="#fdf6ea", border="#c89d54", lines=None, draw_decor=False):
        from PIL import ImageDraw, ImageFont

        im = Image.new("RGB", (600, 840), bg)
        draw = ImageDraw.Draw(im)
        draw.rectangle((18, 18, 582, 822), outline=border, width=4)
        if draw_decor:
            # Draw distinct corner floral/photo block well away from text lines
            draw.ellipse((430, 50, 545, 165), fill="#d97706", outline="#7c2d12", width=3)
            draw.ellipse((455, 75, 520, 140), fill="#fde68a")
        for idx, (txt, y, sz, color) in enumerate(lines or []):
            fnt = ImageFont.load_default(size=sz)
            draw.text((130, y), txt, fill=color, font=fnt)
        buf = io.BytesIO()
        im.save(buf, format=fmt)
        return buf.getvalue()

    def _override_media_ctx(self, tmp_media):
        return override_settings(
            MEDIA_ROOT=tmp_media,
            MEDIA_URL="/media/",
            STORAGES={
                "default": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                },
                "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
            },
        )

    def test_tesseract_tsv_output_is_grouped_into_editable_text_regions(self):
        from .ocr_service import _run_tesseract_ocr_on_path

        tsv = (
            "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
            "5\t1\t1\t1\t1\t1\t20\t30\t45\t14\t92.0\tWedding\n"
            "5\t1\t1\t1\t1\t2\t70\t30\t55\t14\t91.0\tInvitation\n"
        )
        fake_result = type("ProcessResult", (), {"returncode": 0, "stdout": tsv, "stderr": ""})()
        with patch("studio.ocr_service.shutil.which", return_value="tesseract.exe"), patch(
            "studio.ocr_service.subprocess.run", return_value=fake_result
        ):
            result = _run_tesseract_ocr_on_path("card.png")

        self.assertTrue(result["ocr_available"])
        self.assertEqual(len(result["regions"]), 1)
        self.assertEqual(result["regions"][0]["text"], "Wedding Invitation")
        self.assertEqual(result["regions"][0]["x"], 20)
        self.assertEqual(result["regions"][0]["width"], 105)

    def test_unavailable_ocr_is_reported_as_manual_review_not_ready(self):
        image_bytes = self._render_card_bytes(fmt="PNG", lines=[])
        fake_ocr = {
            "ocr_available": False,
            "regions": [],
            "error": "OCR engine unavailable",
        }
        with tempfile.TemporaryDirectory() as tmp_media, self._override_media_ctx(tmp_media):
            admin_user = get_user_model().objects.create_superuser(
                "review_admin", "review@inviteora.test", "AdminPass123!"
            )
            self.client.force_login(admin_user)
            with patch("studio.template_services.detect_image_text_regions", return_value=fake_ocr), patch(
                "studio.template_builder.detect_visual_regions",
                return_value={"visual_regions": [], "canvas_width": 600, "canvas_height": 840},
            ):
                response = self.client.post(
                    reverse("admin:admin_template_upload"),
                    data={
                        "title": "OCR Review Needed",
                        "category": "auto",
                        "status": "published",
                        "template_file": SimpleUploadedFile(
                            "ocr_review_needed.png", image_bytes, content_type="image/png"
                        ),
                    },
                    HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                )

        self.assertEqual(response.status_code, 200)
        report = response.json()["processing_report"]
        self.assertEqual(report["processing_status"], "Manual Review Required")
        self.assertTrue(report["manual_review_required"])
        self.assertEqual(report["ocr_error"], "OCR engine unavailable")
        template = InvitationTemplate.objects.get(title="OCR Review Needed")
        self.assertEqual(template.get_template_mode(), "flattened")
        # Must NOT dump 9 generic placeholder textboxes on top of uncleaned image when OCR is unavailable
        self.assertFalse(any(
            str(obj.get("type") or "").lower() in {"textbox", "i-text", "text"}
            for obj in template.canvas_json["objects"]
        ))
        self.assertTrue(template.canvas_json["objects"][0].get("locked"))
        self.assertFalse(template.canvas_json["objects"][0].get("selectable"))

    def test_universal_upload_wedding_jpg_birthday_jpg_engagement_png_svg_and_review(self):
        with tempfile.TemporaryDirectory() as tmp_media, self._override_media_ctx(tmp_media):
            admin_user = get_user_model().objects.create_superuser(
                "univ_admin", "univ@inviteora.test", "AdminPass123!"
            )
            self.client.force_login(admin_user)

            # 1. Flattened Wedding JPG with generic filename ("card_upload_01.jpg") -> OCR detects category + converts layers
            wed_jpg = self._render_card_bytes(
                fmt="JPEG",
                bg="#faf3e6",
                lines=[
                    ("WEDDING INVITATION", 200, 28, "#854d0e"),
                    ("Aarav & Meera", 310, 40, "#581c1c"),
                    ("12 December 2026", 430, 24, "#49382f"),
                    ("Taj Palace, Jaipur", 500, 24, "#49382f"),
                ],
                draw_decor=True,
            )
            r1 = self.client.post(
                reverse("admin:admin_template_upload"),
                data={
                    "category": "auto",
                    "status": "published",
                    "template_file": SimpleUploadedFile("card_upload_01.jpg", wed_jpg, content_type="image/jpeg"),
                },
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
            self.assertEqual(r1.status_code, 200)
            d1 = r1.json()
            self.assertTrue(d1["ok"])
            self.assertEqual(d1["result_row"]["category_slug"], "wedding")
            rep1 = d1["processing_report"]
            self.assertEqual(rep1["processing_mode"], "auto_ocr_reconstructed")
            self.assertGreaterEqual(rep1["detected_text_count"], 2)
            self.assertTrue(rep1["validation"]["passed"])

            tpl_wed = InvitationTemplate.objects.get(pk=d1["result_row"]["id"])
            self.assertEqual(tpl_wed.get_template_mode(), "editable")
            objs1 = tpl_wed.canvas_json["objects"]
            self.assertTrue(any(o.get("isFlattenedOriginal") for o in objs1))
            self.assertTrue(tpl_wed.default_data.get("clean_background_applied"))
            self.assertFalse(any(o.get("isTextCoverPatch") for o in objs1))
            text_layers1 = [o for o in objs1 if o.get("type") == "textbox"]
            self.assertGreaterEqual(len(text_layers1), 2)
            # Must NOT duplicate generic placeholder names over OCR-detected Wedding card
            self.assertFalse(any("Ananya" in (t.get("text") or "") for t in text_layers1))
            # Paper background must never degrade to black
            self.assertNotEqual(tpl_wed.canvas_json.get("background"), "#000000")

            # 2. Flattened Birthday JPG -> Category Birthday, no Groom/Bride fields, safe background patch
            bday_jpg = self._render_card_bytes(
                fmt="JPEG",
                bg="#fff1e6",
                border="#f97316",
                lines=[
                    ("HAPPY BIRTHDAY", 180, 30, "#c2410c"),
                    ("Turning 10 Today", 310, 34, "#7c2d12"),
                    ("Sunday 18 October", 450, 24, "#431407"),
                    ("Wonderland Hall", 520, 24, "#431407"),
                ],
            )
            r2 = self.client.post(
                reverse("admin:admin_template_upload"),
                data={
                    "title": "",
                    "category": "auto",
                    "status": "published",
                    "template_file": SimpleUploadedFile("birthday_bash_gold.jpg", bday_jpg, content_type="image/jpeg"),
                },
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
            self.assertEqual(r2.status_code, 200)
            d2 = r2.json()
            self.assertTrue(d2["ok"])
            self.assertEqual(d2["result_row"]["category_slug"], "birthday")
            tpl_bday = InvitationTemplate.objects.get(pk=d2["result_row"]["id"])
            bday_layer_names = " ".join(o.get("layerName", "") for o in tpl_bday.canvas_json["objects"])
            self.assertNotIn("Groom", bday_layer_names)
            self.assertNotIn("Bride", bday_layer_names)
            self.assertNotEqual(tpl_bday.canvas_json.get("background"), "#000000")

            # 3. Clean Engagement PNG (no baked text) -> category Engagement + Ring Ceremony editable layers
            eng_png = self._render_card_bytes(fmt="PNG", bg="#fdf2f8", border="#db2777", lines=[])
            r3 = self.client.post(
                reverse("admin:admin_template_upload"),
                data={
                    "category": "auto",
                    "status": "published",
                    "template_file": SimpleUploadedFile("engagement_floral_border.png", eng_png, content_type="image/png"),
                },
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
            self.assertEqual(r3.status_code, 200)
            d3 = r3.json()
            self.assertEqual(d3["result_row"]["category_slug"], "engagement")
            self.assertEqual(d3["processing_report"]["processing_mode"], "category_layered")
            tpl_eng = InvitationTemplate.objects.get(pk=d3["result_row"]["id"])
            eng_texts = " ".join(o.get("text", "") for o in tpl_eng.canvas_json["objects"] if o.get("type") == "textbox")
            self.assertIn("Engagement", eng_texts)

            # 4. Layered SVG Upload (Baby Shower) -> preserves vector + extracts <text> into Textboxes
            svg_bytes = (
                b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 840">'
                b'<rect x="0" y="0" width="600" height="840" fill="#eef6ff"/>'
                b'<circle cx="300" cy="180" r="70" fill="#bae6fd"/>'
                b'<text x="300" y="340" font-size="34" fill="#1e3a8a">Baby Shower</text>'
                b'<text x="300" y="420" font-size="24" fill="#1d4ed8">Honoring Priya &amp; Arjun</text>'
                b'</svg>'
            )
            r4 = self.client.post(
                reverse("admin:admin_template_upload"),
                data={
                    "category": "auto",
                    "status": "published",
                    "template_file": SimpleUploadedFile("pastel_clouds.svg", svg_bytes, content_type="image/svg+xml"),
                },
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
            self.assertEqual(r4.status_code, 200)
            d4 = r4.json()
            self.assertEqual(d4["result_row"]["category_slug"], "baby-shower")
            self.assertEqual(d4["processing_report"]["processing_mode"], "svg_editable")
            self.assertEqual(d4["processing_report"]["detected_text_count"], 2)
            tpl_svg = InvitationTemplate.objects.get(pk=d4["result_row"]["id"])
            self.assertTrue(tpl_svg.is_editor_ready())
            svg_textboxes = [o for o in tpl_svg.canvas_json["objects"] if o.get("type") == "textbox"]
            self.assertEqual(len(svg_textboxes), 2)

            # 5. Admin Quick Review saves Title + OCR Text Correction + Validation Gate
            anniv_cat = Category.objects.get(slug="anniversary")
            first_tb = [o for o in tpl_wed.canvas_json["objects"] if o.get("type") == "textbox"][0]
            r_rev = self.client.post(
                reverse("admin:admin_template_quick_review", args=[tpl_wed.id]),
                data=json.dumps({
                    "model_kind": "invitation",
                    "title": "Royal Gold Wedding Card Reviewed",
                    "category_id": anniv_cat.id,
                    "is_active": True,
                    "text_updates": [{"text_index": 0, "text": "Edited Heading Verified"}],
                }),
                content_type="application/json",
            )
            self.assertEqual(r_rev.status_code, 200)
            self.assertTrue(r_rev.json()["published"])
            tpl_wed.refresh_from_db()
            self.assertEqual(tpl_wed.title, "Royal Gold Wedding Card Reviewed")
            self.assertEqual(tpl_wed.category.slug, "anniversary")
            updated_tbs = [o for o in tpl_wed.canvas_json["objects"] if o.get("type") == "textbox"]
            self.assertEqual(updated_tbs[0]["text"], "Edited Heading Verified")

            # Validation gate keeps template Draft when an asset reference is missing
            tpl_wed.canvas_json["objects"].append({"type": "image", "src": "/media/templates/assets/does-not-exist.png"})
            tpl_wed.save(update_fields=["canvas_json"])
            r_rev_fail = self.client.post(
                reverse("admin:admin_template_quick_review", args=[tpl_wed.id]),
                data=json.dumps({"model_kind": "invitation", "is_active": True}),
                content_type="application/json",
            )
            self.assertEqual(r_rev_fail.status_code, 200)
            self.assertFalse(r_rev_fail.json()["published"])
            self.assertFalse(r_rev_fail.json()["validation"]["passed"])

            # 6. Universal Bulk Upload: valid templates succeed independently even if one invalid file fails
            r_bulk = self.client.post(
                reverse("admin:admin_template_bulk_upload"),
                data={
                    "template_type": "auto",
                    "category": "auto",
                    "status": "published",
                    "files": [
                        SimpleUploadedFile("housewarming_griha.png", self._render_card_bytes(fmt="PNG", bg="#fff7ed"), content_type="image/png"),
                        SimpleUploadedFile("invalid_notes.txt", b"not a template", content_type="text/plain"),
                        SimpleUploadedFile("business_summit.png", self._render_card_bytes(fmt="PNG", bg="#f1f5f9"), content_type="image/png"),
                    ],
                },
            )
            self.assertEqual(r_bulk.status_code, 200)
            self.assertTrue(InvitationTemplate.objects.filter(title="Housewarming Griha").exists())
            self.assertTrue(InvitationTemplate.objects.filter(title="Business Summit").exists())

            # 7. Customer opens auto-converted template, updates copy/bg, saves, reopens
            r_save = self.client.post(
                reverse("api_design_save"),
                data=json.dumps({
                    "title": "Customer Birthday Invite",
                    "width": 600,
                    "height": 840,
                    "legacy_template_slug": tpl_bday.slug,
                    "pages": [{
                        "page_number": 1,
                        "name": "Page 1",
                        "background_color": "#fef3c7",
                        "canvas_json": {
                            "version": "5.3.0",
                            "background": "#fef3c7",
                            "objects": [
                                {"type": "textbox", "layerName": "Birthday Heading", "text": "Rohan Turns 11!", "left": 300, "top": 220, "fontSize": 36, "fontFamily": "Playfair Display", "fill": "#7c2d12", "styles": {}},
                            ],
                        },
                    }],
                }),
                content_type="application/json",
            )
            self.assertEqual(r_save.status_code, 200)
            did = r_save.json()["design_id"]
            r_open = self.client.get(reverse("studio_edit_design", kwargs={"pk": did}))
            self.assertEqual(r_open.status_code, 200)
            self.assertContains(r_open, "Rohan Turns 11!")
            self.assertContains(r_open, "#fef3c7")

    def test_admin_raster_uploads_create_independent_layers_and_save_reopen(self):
        from .models import DesignPage

        uploads = [
            (
                "Wedding",
                "wedding_invitation_test.jpg",
                "JPEG",
                "#faf3e6",
                [
                    ("WEDDING INVITATION", 190, 28, "#854d0e"),
                    ("Aarav & Meera", 320, 38, "#581c1c"),
                    ("18 December 2026", 450, 24, "#49382f"),
                ],
            ),
            (
                "Engagement",
                "engagement_invitation_test.png",
                "PNG",
                "#fdf2f8",
                [
                    ("ENGAGEMENT INVITATION", 190, 26, "#9d174d"),
                    ("Riya & Karan", 320, 38, "#831843"),
                    ("Sunday 6 December", 450, 24, "#500724"),
                ],
            ),
            (
                "Save The Date",
                "save_the_date_test.jpg",
                "JPEG",
                "#f0f9ff",
                [
                    ("SAVE THE DATE", 200, 30, "#075985"),
                    ("Nisha & Dev", 330, 38, "#0c4a6e"),
                    ("Coming 14 February 2027", 460, 24, "#164e63"),
                ],
            ),
        ]

        with tempfile.TemporaryDirectory() as tmp_media, self._override_media_ctx(tmp_media):
            admin_user = get_user_model().objects.create_superuser(
                "layered_admin", "layered@inviteora.test", "AdminPass123!"
            )
            self.client.force_login(admin_user)

            for title, filename, image_format, background, lines in uploads:
                original_bytes = self._render_card_bytes(
                    fmt=image_format,
                    bg=background,
                    lines=lines,
                    draw_decor=True,
                )
                upload_data = {
                    "title": title,
                    "category": "auto",
                    "status": "published",
                }
                image_upload = SimpleUploadedFile(
                    filename,
                    original_bytes,
                    content_type="image/jpeg" if image_format == "JPEG" else "image/png",
                )
                if title == "Engagement":
                    upload_data["template_file"] = SimpleUploadedFile(
                        "flattened_canvas.json",
                        json.dumps({
                            "version": "5.3.0",
                            "width": 600,
                            "height": 840,
                            "objects": [{
                                "type": "image",
                                "version": "5.3.0",
                                "left": 300,
                                "top": 420,
                                "width": 600,
                                "height": 840,
                                "scaleX": 1,
                                "scaleY": 1,
                                "src": "/media/source_invitation.png",
                                "isBackgroundArt": True,
                            }],
                        }).encode("utf-8"),
                        content_type="application/json",
                    )
                    upload_data["template_files"] = [image_upload]
                else:
                    upload_data["template_file"] = image_upload
                response = self.client.post(
                    reverse("admin:admin_template_upload"),
                    data=upload_data,
                    HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                )
                self.assertEqual(response.status_code, 200)
                payload = response.json()
                self.assertTrue(payload["ok"], payload)
                template = InvitationTemplate.objects.get(pk=payload["result_row"]["id"])
                report = payload["processing_report"]
                objects = template.canvas_json.get("objects", [])
                text_layers = [
                    obj for obj in objects
                    if str(obj.get("type") or "").lower() in {"textbox", "i-text", "text"}
                ]

                self.assertGreater(len(objects), 1)
                self.assertTrue(template.has_valid_design_json())
                self.assertTrue(text_layers)
                self.assertEqual(report["processing_status"], template.default_data["processing_report"]["processing_status"])
                self.assertIn(
                    report["processing_status"],
                    {"Ready to Edit", "Manual Review Required"},
                )
                self.assertTrue(report["ocr_available"], report["ocr_error"])
                self.assertGreaterEqual(report["detected_text_count"], 1)
                self.assertEqual(report["processing_mode"], "auto_ocr_reconstructed")
                text_ids = [
                    obj.get("ocrRegionId")
                    for obj in text_layers
                    if obj.get("ocrRegionId")
                ]
                patch_ids = [
                    obj.get("ocrRegionId")
                    for obj in objects
                    if obj.get("isTextCoverPatch") and obj.get("ocrRegionId")
                ]
                self.assertEqual(len(text_ids), report["detected_text_count"])
                self.assertEqual(len(text_ids), len(set(text_ids)))
                self.assertTrue(template.default_data.get("clean_background_applied"))
                self.assertEqual(patch_ids, [])
                for region_id in text_ids:
                    self.assertEqual(
                        sum(obj.get("ocrRegionId") == region_id for obj in text_layers),
                        1,
                    )

                with template.preview_image.open("rb") as saved_original:
                    self.assertEqual(saved_original.read(), original_bytes)

                api_response = self.client.get(
                    reverse("api_template_detail", kwargs={"slug": template.slug}),
                    {"template_id": template.id},
                )
                self.assertEqual(api_response.status_code, 200)
                api_template = api_response.json()["template"]
                self.assertEqual(
                    len(api_template["canvas_json"]["objects"]),
                    len(objects),
                )

                editor_response = self.client.get(
                    f"{reverse('editor', kwargs={'slug': template.slug})}?template_id={template.id}"
                )
                self.assertEqual(editor_response.status_code, 200)

                edited_canvas = json.loads(json.dumps(template.canvas_json))
                edited_text = next(
                    obj for obj in edited_canvas["objects"]
                    if str(obj.get("type") or "").lower() in {"textbox", "i-text", "text"}
                )
                edited_text["text"] = f"Independently Edited {title}"
                save_response = self.client.post(
                    reverse("api_design_save"),
                    data=json.dumps({
                        "title": f"Saved {title} Layers",
                        "width": template.canvas_width,
                        "height": template.canvas_height,
                        "legacy_template_slug": template.slug,
                        "pages": [{
                            "page_number": 1,
                            "name": "Page 1",
                            "background_color": edited_canvas.get("background", "#ffffff"),
                            "canvas_json": edited_canvas,
                        }],
                    }),
                    content_type="application/json",
                )
                self.assertEqual(save_response.status_code, 200)
                design_id = save_response.json()["design_id"]
                saved_page = DesignPage.objects.get(design_id=design_id, page_number=1)
                saved_objects = saved_page.canvas_json["objects"]
                self.assertEqual(len(saved_objects), len(objects))
                self.assertTrue(any(obj.get("text") == f"Independently Edited {title}" for obj in saved_objects))

                reopen_response = self.client.get(
                    reverse("studio_edit_design", kwargs={"pk": design_id})
                )
                self.assertEqual(reopen_response.status_code, 200)
                self.assertContains(reopen_response, f"Independently Edited {title}")

                template.refresh_from_db()
                self.assertNotEqual(
                    next(
                        obj.get("text") for obj in template.canvas_json["objects"]
                        if str(obj.get("type") or "").lower() in {"textbox", "i-text", "text"}
                    ),
                    f"Independently Edited {title}",
                )

                if title == "Save The Date":
                    from .template_builder import reprocess_template_design_json

                    background = next(
                        obj for obj in template.canvas_json["objects"]
                        if obj.get("isFlattenedOriginal")
                    )
                    template.canvas_json = {
                        "version": "5.3.0",
                        "width": template.canvas_width,
                        "height": template.canvas_height,
                        "objects": [background],
                    }
                    template.save(update_fields=["canvas_json"])
                    recovery_mode = reprocess_template_design_json(template)
                    template.save()
                    template.refresh_from_db()
                    self.assertNotEqual(recovery_mode, "deduplicated")
                    self.assertGreater(len(template.canvas_json["objects"]), 1)
                    self.assertTrue(any(
                        str(obj.get("type") or "").lower() in {"textbox", "i-text", "text"}
                        for obj in template.canvas_json["objects"]
                    ))
                    with template.preview_image.open("rb") as saved_original:
                        self.assertEqual(saved_original.read(), original_bytes)


class AdminListDetailAndSaveRedirectTests(TestCase):
    def setUp(self):
        from .category_detector import ensure_supported_categories

        ensure_supported_categories()
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)

    def test_admin_upload_save_redirects_to_detail_page_and_renders_compact_list(self):
        with tempfile.TemporaryDirectory() as tmp_media, override_settings(
            MEDIA_ROOT=tmp_media,
            MEDIA_URL="/media/",
            STORAGES={
                "default": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                },
                "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
            },
        ):
            admin_user = get_user_model().objects.create_superuser(
                "clean_admin", "clean@inviteora.test", "AdminPass123!"
            )
            self.client.force_login(admin_user)

            # 1. Standard Django Admin Add Save redirects to saved Template Detail Page, not the huge changelist
            buf = io.BytesIO()
            Image.new("RGB", (600, 840), "#f9efe2").save(buf, format="JPEG")
            wed_cat = Category.objects.get(slug="wedding")
            r_add = self.client.post(
                reverse("admin:studio_invitationtemplate_add"),
                data={
                    "title": "Clean Redirect Wedding JPG",
                    "slug": "clean-redirect-wedding-jpg",
                    "category": wed_cat.id,
                    "subtitle": "Clean Save Redirect",
                    "canvas_width": 600,
                    "canvas_height": 840,
                    "orientation": "portrait",
                    "auto_generate_design_json": "on",
                    "canvas_json": "{}",
                    "theme_color": "#f9efe2",
                    "secondary_color": "#efe4d2",
                    "accent_color": "#c89d54",
                    "text_color": "#3c2a1e",
                    "font_family": "DM Sans",
                    "heading_font": "Playfair Display",
                    "script_font": "Great Vibes",
                    "layout_style": "royal-arch",
                    "motif_key": "none",
                    "texture_style": "silk",
                    "palette_name": "Ivory & Champagne Gold",
                    "default_data": "{}",
                    "display_order": 0,
                    "is_active": "on",
                    "preview_image": SimpleUploadedFile("clean_redirect.jpg", buf.getvalue(), content_type="image/jpeg"),
                },
            )
            tpl = InvitationTemplate.objects.get(slug="clean-redirect-wedding-jpg")
            expected_detail_url = reverse("admin:studio_invitationtemplate_change", args=[tpl.pk])
            self.assertEqual(r_add.status_code, 302)
            self.assertEqual(r_add["Location"], expected_detail_url)

            # Follow detail page -> clear notification, visual comparison, layer counts, collapsed JSON
            r_detail = self.client.get(expected_detail_url)
            self.assertEqual(r_detail.status_code, 200)
            self.assertContains(r_detail, "Original Uploaded Design")
            self.assertContains(r_detail, "Generated Thumbnail / Card")
            self.assertContains(r_detail, "Total Layers:")
            self.assertContains(r_detail, "Editable Textboxes:")
            self.assertContains(r_detail, "collapse")
            self.assertContains(r_detail, "Preview / Edit in Studio")

            # 2. Universal Upload non-AJAX Save redirects straight to the saved Template Detail Page
            buf2 = io.BytesIO()
            Image.new("RGB", (600, 840), "#fff1e6").save(buf2, format="JPEG")
            r_univ = self.client.post(
                reverse("admin:admin_template_upload"),
                data={
                    "title": "Universal JPG Save Test",
                    "category": "auto",
                    "status": "published",
                    "template_file": SimpleUploadedFile("birthday_save_test.jpg", buf2.getvalue(), content_type="image/jpeg"),
                },
            )
            tpl2 = InvitationTemplate.objects.get(title="Universal JPG Save Test")
            self.assertEqual(r_univ.status_code, 302)
            self.assertEqual(r_univ["Location"], reverse("admin:studio_invitationtemplate_change", args=[tpl2.pk]))

            # 3. Compact InvitationTemplate Admin list page: 25/page, clean columns, zero raw JSON in table cells
            r_list = self.client.get(reverse("admin:studio_invitationtemplate_changelist"))
            self.assertEqual(r_list.status_code, 200)
            html_list = r_list.content.decode("utf-8", "ignore")
            for header in ("Thumbnail", "File Type", "Editable Status", "Processing Status", "Published Status", "Created Date"):
                self.assertIn(header, html_list)
            tbl_start = html_list.find('id="result_list"')
            tbl_end = html_list.find("</table>", tbl_start)
            table_html = html_list[tbl_start:tbl_end] if tbl_start > 0 else ""
            self.assertNotIn('"version"', table_html)
            self.assertNotIn('"objects"', table_html)
            self.assertNotIn('"ocr_regions"', table_html)
            self.assertLessEqual(table_html.count("<tr"), 27)  # 1 header + <=25 data rows

            # 4. Paginated Templates Hub (/admin/templates/)
            r_hub = self.client.get(reverse("admin:admin_templates_hub"))
            self.assertEqual(r_hub.status_code, 200)
            self.assertContains(r_hub, "Editable Status")
            self.assertContains(r_hub, "Processing Status")
            hub_html = r_hub.content.decode("utf-8", "ignore")
            h_start = hub_html.find('class="inv-table"')
            h_end = hub_html.find("</table>", h_start)
            hub_tbl = hub_html[h_start:h_end] if h_start > 0 else ""
            self.assertLessEqual(hub_tbl.count("<tr"), 21)  # 1 header + <=20 rows per page


class WhiteCanvasContainFramingTests(TestCase):
    def setUp(self):
        from .category_detector import ensure_supported_categories

        ensure_supported_categories()
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)

    def test_jpg_png_portrait_landscape_white_canvas_contain_and_no_split_overlays(self):
        from PIL import ImageDraw, ImageFont
        from .template_builder import build_editable_design_json_for_template

        with tempfile.TemporaryDirectory() as tmp_media, override_settings(
            MEDIA_ROOT=tmp_media,
            MEDIA_URL="/media/",
            STORAGES={
                "default": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                },
                "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
            },
        ):
            admin_user = get_user_model().objects.create_superuser(
                "frame_admin", "frame@inviteora.test", "AdminPass123!"
            )
            self.client.force_login(admin_user)

            # 1. Portrait JPG with OCR text -> white workspace canvas, complete centered image, cover patches + textboxes above
            im_p = Image.new("RGB", (600, 900), "#faf3e6")
            d_p = ImageDraw.Draw(im_p)
            d_p.rectangle((20, 20, 580, 880), outline="#b4832c", width=4)
            d_p.text((150, 220), "WEDDING INVITATION", fill="#7c2d12", font=ImageFont.load_default(size=28))
            d_p.text((190, 340), "Rohan & Kavya", fill="#581c1c", font=ImageFont.load_default(size=36))
            buf_p = io.BytesIO()
            im_p.save(buf_p, format="JPEG")

            r_p = self.client.post(
                reverse("admin:admin_template_upload"),
                data={
                    "category": "auto",
                    "status": "published",
                    "template_file": SimpleUploadedFile("portrait_wedding.jpg", buf_p.getvalue(), content_type="image/jpeg"),
                },
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
            self.assertEqual(r_p.status_code, 200)
            tpl_p = InvitationTemplate.objects.get(pk=r_p.json()["result_row"]["id"])
            self.assertEqual(tpl_p.canvas_json["background"], "#ffffff")
            img_obj_p = tpl_p.canvas_json["objects"][0]
            self.assertEqual(img_obj_p["type"], "image")
            self.assertEqual(img_obj_p["scaleX"], img_obj_p["scaleY"])
            self.assertEqual(img_obj_p["left"], 300.0)
            self.assertEqual(img_obj_p["top"], 450.0)
            self.assertGreaterEqual(len([o for o in tpl_p.canvas_json["objects"] if o.get("type") == "textbox"]), 2)

            # 2. Landscape clean PNG (0 OCR text) -> white canvas, NO maroon fill, NO gold divider/circle block, contrast ink
            im_l = Image.new("RGB", (1000, 600), "#f8efe2")
            d_l = ImageDraw.Draw(im_l)
            d_l.rectangle((18, 18, 982, 582), outline="#0b4d44", width=5)
            buf_l = io.BytesIO()
            im_l.save(buf_l, format="PNG")

            r_l = self.client.post(
                reverse("admin:admin_template_upload"),
                data={
                    "category": "auto",
                    "status": "published",
                    "template_file": SimpleUploadedFile("emerald_palace_wedding.png", buf_l.getvalue(), content_type="image/png"),
                },
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
            self.assertEqual(r_l.status_code, 200)
            tpl_l = InvitationTemplate.objects.get(pk=r_l.json()["result_row"]["id"])
            self.assertEqual(tpl_l.canvas_json["background"], "#ffffff")
            self.assertEqual(tpl_l.canvas_width, 1000)
            self.assertEqual(tpl_l.canvas_height, 600)
            l_objs = tpl_l.canvas_json["objects"]
            self.assertFalse(any(o.get("layerName") in {"Couple Photo", "Gold Divider Top", "Gold Divider Center"} for o in l_objs))
            self.assertFalse(any(o.get("fill") == "#fff8eb" for o in l_objs if o.get("type") == "textbox"))

            # 3. Mismatched Canvas vs Image Aspect Ratio -> uses CONTAIN scale (min), white canvas stays visible in margins
            tpl_l.canvas_width = 800
            tpl_l.canvas_height = 1000
            cjson_fit, _ = build_editable_design_json_for_template(tpl_l, include_photo_frame=True)
            self.assertEqual(cjson_fit["background"], "#ffffff")
            base_img = cjson_fit["objects"][0]
            self.assertEqual(base_img["scaleX"], 0.8)  # min(800/1000, 1000/600) = 0.8 (NO crop!)
            self.assertEqual(base_img["scaleY"], 0.8)
            self.assertEqual(base_img["left"], 400.0)
            self.assertEqual(base_img["top"], 500.0)


class UniversalOcrInpaintingAndCoordinateTests(TestCase):
    def setUp(self):
        from .category_detector import ensure_supported_categories

        ensure_supported_categories()
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)

    def _override_media_ctx(self, tmp_media):
        return override_settings(
            MEDIA_ROOT=tmp_media,
            MEDIA_URL="/media/",
            STORAGES={
                "default": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                },
                "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
            },
        )

    def _make_textured_card_bytes(self, fmt="JPEG", size=(640, 900), base_rgb=(245, 224, 198), ink_rgb=(90, 22, 28), lines=None):
        from PIL import ImageDraw, ImageFont

        w, h = size
        im = Image.new("RGB", (w, h), base_rgb)
        pix = im.load()
        # Subtle warm vertical gradient & paper variation (not pure white) so any white rectangular patch stands out
        for yy in range(h):
            delta = int(round((yy / max(1, h - 1) - 0.5) * 18))
            row_col = (
                max(0, min(255, base_rgb[0] - delta)),
                max(0, min(255, base_rgb[1] - delta)),
                max(0, min(255, base_rgb[2] - delta)),
            )
            for xx in range(w):
                pix[xx, yy] = row_col

        draw = ImageDraw.Draw(im)
        # Decorative border and corner ornament
        draw.rectangle((18, 18, w - 18, h - 18), outline=(180, 130, 52), width=4)
        draw.ellipse((32, 32, 110, 110), fill=(195, 95, 85), outline=(120, 40, 35), width=2)

        for txt, y_frac, fsize in (lines or []):
            fnt = ImageFont.load_default(size=fsize)
            bbox = draw.textbbox((0, 0), txt, font=fnt)
            tw = bbox[2] - bbox[0]
            draw.text(((w - tw) // 2, int(h * y_frac)), txt, fill=ink_rgb, font=fnt)

        buf = io.BytesIO()
        im.save(buf, format=fmt)
        return buf.getvalue()

    def test_inpainting_removes_original_text_without_white_patches_and_preserves_decor(self):
        from .ocr_service import create_clean_background_image, detect_image_text_regions, generate_clean_cover_patch

        card_bytes = self._make_textured_card_bytes(
            fmt="PNG",
            size=(640, 900),
            base_rgb=(238, 212, 184),
            ink_rgb=(85, 20, 25),
            lines=[
                ("BABY SHOWER", 0.24, 30),
                ("Priya & Arjun", 0.42, 38),
                ("15 NOVEMBER 2026", 0.58, 24),
                ("Rosewood Garden", 0.72, 24),
            ],
        )
        ocr_res = detect_image_text_regions(card_bytes, target_width=640, target_height=900, category_slug="baby-shower")
        self.assertTrue(ocr_res["ocr_available"], ocr_res.get("error"))
        self.assertGreaterEqual(len(ocr_res["regions"]), 3)

        clean_bytes = create_clean_background_image(card_bytes, ocr_res["regions"], canvas_w=640, canvas_h=900)
        orig_im = Image.open(io.BytesIO(card_bytes)).convert("RGB")
        clean_im = Image.open(io.BytesIO(clean_bytes)).convert("RGB")

        # 1. Original corner ornament & border pixels remain untouched
        self.assertEqual(clean_im.getpixel((70, 70)), orig_im.getpixel((70, 70)))
        self.assertEqual(clean_im.getpixel((18, 200)), orig_im.getpixel((18, 200)))

        # 2. Original dark text ink pixels inside OCR regions are gone AND not replaced by white (255,255,255)
        for reg in ocr_res["regions"]:
            if reg.get("skip_auto_convert"):
                continue
            rx0 = max(0, int(reg["x"]))
            ry0 = max(0, int(reg["y"]))
            rx1 = min(640, int(reg["x"] + reg["width"]))
            ry1 = min(900, int(reg["y"] + reg["height"]))
            crop = clean_im.crop((rx0, ry0, rx1, ry1))
            dark_ink_left = sum(1 for r, g, b in crop.getdata() if r < 140 and g < 80 and b < 80)
            white_patch_px = sum(1 for r, g, b in crop.getdata() if r > 250 and g > 250 and b > 250)
            self.assertEqual(dark_ink_left, 0, f"Original text ink left in {reg['text']!r}")
            self.assertEqual(white_patch_px, 0, f"White patch artifacts found in {reg['text']!r}")

        # 3. Cover patch API generates stroke-masked transparent PNG (never opaque white rectangle)
        first_reg = ocr_res["regions"][0]
        patch = generate_clean_cover_patch(
            card_bytes,
            x=first_reg["x"],
            y=first_reg["y"],
            width=first_reg["width"],
            height=first_reg["height"],
            mode="inpaint",
            canvas_w=640,
            canvas_h=900,
            return_bytes=True,
            patch_kind="text",
        )
        p_im = Image.open(io.BytesIO(patch["png_bytes"])).convert("RGBA")
        alphas = list(p_im.getdata(3))
        self.assertGreater(sum(1 for a in alphas if a == 0), 0, "Expected transparent non-stroke margin in patch")

    def test_coordinate_roundtrip_across_aspect_ratios_and_image_rect(self):
        from .ocr_service import _to_image_coords, detect_image_text_regions, image_box_to_canvas_box

        # Landscape 1200x800 image placed on 800x1000 portrait canvas (contain fit -> scale=800/1200=2/3, off_x=0, off_y=233.33)
        land_bytes = self._make_textured_card_bytes(
            fmt="PNG",
            size=(1200, 800),
            lines=[("BIRTHDAY BASH", 0.35, 42), ("24 OCTOBER 2026", 0.55, 28)],
        )
        ocr_res = detect_image_text_regions(land_bytes, target_width=800, target_height=1000, category_slug="birthday")
        self.assertTrue(ocr_res["ocr_available"])
        self.assertAlmostEqual(ocr_res["image_offset_x"], 0.0, delta=0.5)
        self.assertAlmostEqual(ocr_res["image_offset_y"], 233.33, delta=1.0)
        self.assertAlmostEqual(ocr_res["image_scale_x"], ocr_res["image_scale_y"], delta=0.0001)

        # Round-trip canvas box back to natural image pixels
        for reg in ocr_res["regions"]:
            ix0, iy0, ix1, iy1 = _to_image_coords(
                reg["x"], reg["y"], reg["width"], reg["height"], 1200, 800, canvas_w=800, canvas_h=1000
            )
            self.assertAlmostEqual(ix0, reg["nat_x"], delta=2.0)
            self.assertAlmostEqual(iy0, reg["nat_y"], delta=2.0)
            self.assertAlmostEqual(ix1 - ix0, reg["nat_width"], delta=3.0)
            self.assertAlmostEqual(iy1 - iy0, reg["nat_height"], delta=3.0)

        # Custom image_rect offset/scaled on canvas
        custom_rect = {"x": 50.0, "y": 100.0, "width": 600.0, "height": 400.0}
        cx, cy, cw, ch, _, _ = image_box_to_canvas_box(300, 200, 120, 40, 1200, 800, image_rect=custom_rect)
        self.assertAlmostEqual(cx, 200.0, delta=0.5)
        self.assertAlmostEqual(cy, 200.0, delta=0.5)
        self.assertAlmostEqual(cw, 60.0, delta=0.5)
        self.assertAlmostEqual(ch, 20.0, delta=0.5)

    def test_low_confidence_garbled_ocr_skipped_and_flagged_for_manual_review(self):
        from .ocr_service import _score_ocr_region

        conf_bad, rev_bad, _, _, skip_bad = _score_ocr_region("yee,", 411, 42, 24, 736)
        self.assertTrue(rev_bad)
        self.assertTrue(skip_bad)
        self.assertLess(conf_bad, 0.60)

        conf_good, rev_good, _, _, skip_good = _score_ocr_region("TIME", 353, 35, 10, 736)
        self.assertFalse(rev_good)
        self.assertFalse(skip_good)
        self.assertGreaterEqual(conf_good, 0.72)

    def test_fallback_cover_patch_used_only_when_clean_background_unavailable(self):
        from .template_builder import build_auto_converted_design_json

        card_bytes = self._make_textured_card_bytes(
            fmt="PNG",
            size=(600, 840),
            lines=[("ANNIVERSARY", 0.30, 34), ("25 YEARS", 0.50, 30)],
        )
        ocr_res = {
            "ocr_available": True,
            "image_width": 600,
            "image_height": 840,
            "canvas_width": 600,
            "canvas_height": 840,
            "regions": [
                {"id": "ocr_a1", "text": "ANNIVERSARY", "x": 180, "y": 250, "width": 240, "height": 34, "font_size": 34, "text_color": "#551419", "role": "Invitation Heading", "confidence": 0.9, "needs_review": False},
            ],
        }
        tpl = InvitationTemplate.objects.first()
        with patch("studio.template_builder.create_clean_background_image", side_effect=RuntimeError("boom")):
            cjson, defs = build_auto_converted_design_json(
                tpl, card_bytes, "/media/orig.png", 600, 840, ocr_res, {"visual_regions": []},
                lambda fname, b: f"/media/test/{fname}",
            )
        self.assertFalse(defs["clean_background_applied"])
        self.assertTrue(any(o.get("isTextCoverPatch") for o in cjson["objects"]))

    def test_upload_jpg_and_png_categories_edit_save_reopen_export_and_video_studio(self):
        with tempfile.TemporaryDirectory() as tmp_media, self._override_media_ctx(tmp_media):
            admin_user = get_user_model().objects.create_superuser(
                "e2e_ocr_admin", "e2e_ocr@inviteora.test", "AdminPass123!"
            )
            self.client.force_login(admin_user)

            cases = [
                ("birthday_party.jpg", "JPEG", "birthday", [("HAPPY BIRTHDAY", 0.25, 32), ("Aarav Turns 5", 0.45, 36), ("20 December 2026", 0.65, 22)]),
                ("baby_shower_bloom.png", "PNG", "baby-shower", [("BABY SHOWER", 0.25, 32), ("Priya & Arjun", 0.45, 36), ("15 November 2026", 0.65, 22)]),
                ("anniversary_gala.jpg", "JPEG", "anniversary", [("ANNIVERSARY GALA", 0.25, 30), ("Rajesh & Sunita", 0.45, 34), ("25 Years Together", 0.65, 22)]),
            ]
            for fname, fmt, expected_cat, lines in cases:
                raw_bytes = self._make_textured_card_bytes(fmt=fmt, size=(640, 900), lines=lines)
                ctype = "image/jpeg" if fmt == "JPEG" else "image/png"
                resp = self.client.post(
                    reverse("admin:admin_template_upload"),
                    data={"category": "auto", "status": "published", "template_file": SimpleUploadedFile(fname, raw_bytes, content_type=ctype)},
                    HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                )
                self.assertEqual(resp.status_code, 200)
                data = resp.json()
                self.assertTrue(data["ok"], data)
                self.assertEqual(data["result_row"]["category_slug"], expected_cat)
                tpl = InvitationTemplate.objects.get(pk=data["result_row"]["id"])
                objs = tpl.canvas_json["objects"]
                text_objs = [o for o in objs if o.get("type") == "textbox"]
                self.assertGreaterEqual(len(text_objs), 2)
                self.assertTrue(tpl.default_data.get("clean_background_applied"))
                self.assertFalse(any(o.get("isTextCoverPatch") for o in objs))

                # Original uploaded image remains unmodified
                with tpl.preview_image.open("rb") as orig_fh:
                    self.assertEqual(orig_fh.read(), raw_bytes)

                # Edit first text layer, save design, reopen, and export PDF
                edited_json = json.loads(json.dumps(tpl.canvas_json))
                first_tb = next(o for o in edited_json["objects"] if o.get("type") == "textbox")
                first_tb["text"] = f"Custom {expected_cat.title()}"
                first_tb["left"] += 15
                r_save = self.client.post(
                    reverse("api_design_save"),
                    data=json.dumps({
                        "title": f"Saved {expected_cat}",
                        "width": tpl.canvas_width,
                        "height": tpl.canvas_height,
                        "legacy_template_slug": tpl.slug,
                        "pages": [{"page_number": 1, "name": "Page 1", "background_color": "#ffffff", "canvas_json": edited_json}],
                    }),
                    content_type="application/json",
                )
                self.assertEqual(r_save.status_code, 200)
                did = r_save.json()["design_id"]
                r_reopen = self.client.get(reverse("studio_edit_design", kwargs={"pk": did}))
                self.assertEqual(r_reopen.status_code, 200)
                self.assertContains(r_reopen, f"Custom {expected_cat.title()}")

                exp_buf = io.BytesIO()
                Image.new("RGB", (120, 160), "#ffffff").save(exp_buf, format="PNG")
                r_pdf = self.client.post(
                    reverse("export_pdf"),
                    data=json.dumps({
                        "image_data": "data:image/png;base64," + base64.b64encode(exp_buf.getvalue()).decode("ascii"),
                        "filename": f"{expected_cat}.pdf",
                    }),
                    content_type="application/json",
                )
                self.assertEqual(r_pdf.status_code, 200)
                self.assertTrue(r_pdf.content.startswith(b"%PDF-"))

            # Existing editable template & Video Studio remain intact
            existing_tpl = InvitationTemplate.objects.filter(is_active=True).exclude(slug__startswith="birthday-").first()
            self.assertEqual(self.client.get(reverse("editor", kwargs={"slug": existing_tpl.slug})).status_code, 200)
            vt = VideoTemplate.objects.filter(is_active=True).first()
            if vt:
                self.assertEqual(self.client.get(reverse("video_studio_template", kwargs={"slug": vt.slug})).status_code, 200)

    def test_garbled_mojibake_ocr_flagged_and_thin_light_ink_preserved(self):
        from PIL import ImageDraw, ImageFilter, ImageFont
        from .ocr_service import _sample_region_colors, _score_ocr_region

        # Multi-char mojibake / punctuation gibberish must be skipped and trigger manual review
        for garbled in ("Öe#räfööüFTöWdiifd.", "/Jha'J", "ee?un.onq", "yee,"):
            conf, needs_rev, _align, _font, skip = _score_ocr_region(garbled, 120, 200, 24, 1024)
            self.assertLess(conf, 0.60, garbled)
            self.assertTrue(needs_rev, garbled)
            self.assertTrue(skip, garbled)

        # Bullet-prefixed phrase flags review without breaking readable normal text
        conf_b, needs_b, _, _, skip_b = _score_ocr_region("•ted to Join us", 400, 140, 18, 1024)
        self.assertTrue(needs_b)
        self.assertFalse(skip_b)
        self.assertLess(conf_b, 0.72)

        for valid in ("Aisha's Mehndi", "11 SHREE GANESHAYA NAMAH 11", "06:00 PM", "12th", "Mr.", "rsvp@invite.in"):
            conf_v, needs_v, _, _, skip_v = _score_ocr_region(valid, 200, 140, 20, 1024)
            self.assertFalse(skip_v, valid)
            if len(valid) > 4 and valid != "12th":
                self.assertFalse(needs_v, (valid, conf_v))

        # Thin light/white anti-aliased stroke on rich orange must keep bright core ink (not halo orange)
        im = Image.new("RGB", (140, 70), (221, 121, 30))
        d = ImageDraw.Draw(im)
        d.text((34, 22), "12th", fill=(255, 250, 240), font=ImageFont.load_default(size=18))
        im = im.filter(ImageFilter.GaussianBlur(radius=0.6))
        bg_hex, fg_hex = _sample_region_colors(im, 32, 20, 48, 26)
        r_val = int(fg_hex[1:3], 16)
        g_val = int(fg_hex[3:5], 16)
        b_val = int(fg_hex[5:7], 16)
        self.assertTrue(bg_hex.startswith("#"))
        self.assertGreaterEqual(r_val, 240, fg_hex)
        self.assertGreaterEqual(g_val, 210, fg_hex)
        self.assertGreaterEqual(b_val, 170, fg_hex)


class AdminUploadJsonResponseContractTests(TestCase):
    def setUp(self):
        from .category_detector import ensure_supported_categories

        ensure_supported_categories()

    def test_upload_endpoint_returns_structured_json_for_auth_csrf_errors_and_success(self):
        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import Client
        from PIL import ImageDraw, ImageFont

        with tempfile.TemporaryDirectory() as tmp_media, override_settings(
            DEBUG=False,
            MEDIA_ROOT=tmp_media,
            MEDIA_URL="/media/",
            STORAGES={
                "default": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                },
                "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
            },
        ):
            User = get_user_model()
            admin_user = User.objects.create_superuser("ajax_adm", "ajax@inviteora.test", "Pass123!")
            customer_user = User.objects.create_user("ajax_cust", "cust@inviteora.test", "Pass123!")

            # 1. Unauthenticated GET preserves redirect to admin login
            c_anon = Client(enforce_csrf_checks=True)
            r_get_anon = c_anon.get("/admin/templates/upload/")
            self.assertEqual(r_get_anon.status_code, 302)
            self.assertIn("/admin/login/", r_get_anon["Location"])

            # 2. Unauthenticated AJAX POST with valid CSRF returns 401 JSON (never HTML login redirect)
            c_anon.get("/admin/login/")
            csrf_anon = c_anon.cookies["csrftoken"].value
            r_ajax_anon = c_anon.post(
                "/admin/templates/upload/",
                data={"csrfmiddlewaretoken": csrf_anon, "ajax": "1"},
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                HTTP_ACCEPT="application/json",
                HTTP_X_CSRFTOKEN=csrf_anon,
            )
            self.assertEqual(r_ajax_anon.status_code, 401)
            self.assertIn("application/json", r_ajax_anon["Content-Type"])
            self.assertEqual(r_ajax_anon.json()["code"], "auth_required")

            # 3. Authenticated non-staff AJAX POST returns 403 JSON (never HTML redirect)
            c_cust = Client(enforce_csrf_checks=True)
            c_cust.force_login(customer_user)
            c_cust.get("/")
            csrf_cust = c_cust.cookies["csrftoken"].value
            r_ajax_cust = c_cust.post(
                "/admin/templates/upload/",
                data={"csrfmiddlewaretoken": csrf_cust, "ajax": "1"},
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                HTTP_ACCEPT="application/json",
                HTTP_X_CSRFTOKEN=csrf_cust,
            )
            self.assertEqual(r_ajax_cust.status_code, 403)
            self.assertIn("application/json", r_ajax_cust["Content-Type"])
            self.assertEqual(r_ajax_cust.json()["code"], "permission_denied")

            # 4. Bad CSRF on AJAX POST returns 403 JSON, whereas non-AJAX keeps HTML 403
            c_adm = Client(enforce_csrf_checks=True)
            c_adm.force_login(admin_user)
            c_adm.get("/admin/templates/upload/")
            csrf_adm = c_adm.cookies["csrftoken"].value

            r_bad_csrf_ajax = c_adm.post(
                "/admin/templates/upload/",
                data={"ajax": "1"},
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                HTTP_ACCEPT="application/json",
                HTTP_X_CSRFTOKEN="invalid_token",
            )
            self.assertEqual(r_bad_csrf_ajax.status_code, 403)
            self.assertIn("application/json", r_bad_csrf_ajax["Content-Type"])
            self.assertEqual(r_bad_csrf_ajax.json()["code"], "csrf_failed")

            r_bad_csrf_html = c_adm.post("/admin/templates/upload/", data={"title": "Test"})
            self.assertEqual(r_bad_csrf_html.status_code, 403)
            self.assertIn("text/html", r_bad_csrf_html["Content-Type"])

            # 5. Non-numeric category returns 400 JSON instead of unhandled 500 ValueError HTML
            r_bad_cat = c_adm.post(
                "/admin/templates/upload/",
                data={"csrfmiddlewaretoken": csrf_adm, "ajax": "1", "category": "wedding"},
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                HTTP_ACCEPT="application/json",
                HTTP_X_CSRFTOKEN=csrf_adm,
            )
            self.assertEqual(r_bad_cat.status_code, 400)
            self.assertIn("application/json", r_bad_cat["Content-Type"])
            self.assertFalse(r_bad_cat.json()["ok"])

            # 6. Missing file returns 400 JSON
            r_missing = c_adm.post(
                "/admin/templates/upload/",
                data={"csrfmiddlewaretoken": csrf_adm, "ajax": "1", "category": "auto"},
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                HTTP_ACCEPT="application/json",
                HTTP_X_CSRFTOKEN=csrf_adm,
            )
            self.assertEqual(r_missing.status_code, 400)
            self.assertIn("application/json", r_missing["Content-Type"])
            self.assertFalse(r_missing.json()["ok"])

            # 7. Real JPG & PNG AJAX uploads return valid 200 JSON, and duplicate returns 409 JSON
            for fmt, fname, ctype in (
                ("JPEG", "wedding_ajax_ok.jpg", "image/jpeg"),
                ("PNG", "birthday_ajax_ok.png", "image/png"),
            ):
                im = Image.new("RGB", (600, 840), "#fbf5ea")
                d = ImageDraw.Draw(im)
                d.text((160, 220), "SAVE THE DATE" if fmt == "JPEG" else "HAPPY BIRTHDAY", fill="#5c1622", font=ImageFont.load_default(size=28))
                buf = io.BytesIO()
                im.save(buf, format=fmt)
                r_ok = c_adm.post(
                    "/admin/templates/upload/",
                    data={
                        "csrfmiddlewaretoken": csrf_adm,
                        "ajax": "1",
                        "category": "auto",
                        "status": "published",
                        "template_file": SimpleUploadedFile(fname, buf.getvalue(), content_type=ctype),
                    },
                    HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                    HTTP_ACCEPT="application/json",
                    HTTP_X_CSRFTOKEN=csrf_adm,
                )
                self.assertEqual(r_ok.status_code, 200, r_ok.content)
                self.assertIn("application/json", r_ok["Content-Type"])
                payload = r_ok.json()
                self.assertTrue(payload["ok"])
                self.assertTrue(payload["result_row"]["id"])

                if fmt == "JPEG":
                    r_dup = c_adm.post(
                        "/admin/templates/upload/",
                        data={
                            "csrfmiddlewaretoken": csrf_adm,
                            "ajax": "1",
                            "category": "auto",
                            "status": "published",
                            "template_file": SimpleUploadedFile(fname, buf.getvalue(), content_type=ctype),
                        },
                        HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                        HTTP_ACCEPT="application/json",
                        HTTP_X_CSRFTOKEN=csrf_adm,
                    )
                    self.assertEqual(r_dup.status_code, 409)
                    self.assertIn("application/json", r_dup["Content-Type"])
                    self.assertTrue(r_dup.json()["duplicate"])

            # 8. Quick review save endpoint returns 404 JSON on missing ID instead of HTML 404
            r_rev_missing = c_adm.post(
                "/admin/templates/999999/review/",
                data=json.dumps({"title": "Missing"}),
                content_type="application/json",
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                HTTP_ACCEPT="application/json",
                HTTP_X_CSRFTOKEN=csrf_adm,
            )
            self.assertEqual(r_rev_missing.status_code, 404)
            self.assertIn("application/json", r_rev_missing["Content-Type"])
            self.assertFalse(r_rev_missing.json()["ok"])


class Template55OverlapAndEditabilityFixTests(TestCase):
    def setUp(self):
        from .category_detector import ensure_supported_categories

        ensure_supported_categories()

    def test_template55_failed_ocr_and_reprocess_avoid_placeholder_overlap(self):
        from django.contrib.auth import get_user_model
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .ocr_service import _score_ocr_region
        from .template_builder import reprocess_template_design_json

        # Garbled cursive tokens with unmatched parenthesis from small images must be skipped
        conf_g, needs_g, _, _, skip_g = _score_ocr_region("(Mdmga", 131, 95, 29, 350)
        self.assertLess(conf_g, 0.60)
        self.assertTrue(needs_g)
        self.assertTrue(skip_g)

        buf = io.BytesIO()
        Image.new("RGB", (350, 350), "#ede6d6").save(buf, format="JPEG")
        raw_jpg = buf.getvalue()

        with tempfile.TemporaryDirectory() as tmp_media, override_settings(
            MEDIA_ROOT=tmp_media,
            MEDIA_URL="/media/",
            STORAGES={
                "default": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": tmp_media, "base_url": "/media/"},
                },
                "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
            },
        ):
            admin_user = get_user_model().objects.create_superuser("t55_adm", "t55@inviteora.test", "Pass123!")
            self.client.force_login(admin_user)

            # Simulate Linux server without Tesseract OCR (exact Template 55 condition)
            no_tesseract = {"ocr_available": False, "regions": [], "error": "Tesseract OCR is not installed or not on PATH."}
            with patch("studio.template_services.detect_image_text_regions", return_value=no_tesseract):
                r = self.client.post(
                    reverse("admin:admin_template_upload"),
                    data={
                        "category": "auto",
                        "status": "published",
                        "template_file": SimpleUploadedFile("71muLHkBwWL._UF350,350_QL80_.jpg", raw_jpg, content_type="image/jpeg"),
                    },
                    HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                )
            self.assertEqual(r.status_code, 200)
            data = r.json()
            rep = data["processing_report"]
            self.assertEqual(rep["processing_status"], "Manual Review Required")
            self.assertEqual(rep["detected_text_count"], 0)
            tpl = InvitationTemplate.objects.get(pk=data["result_row"]["id"])
            self.assertEqual(tpl.get_template_mode(), "flattened")
            self.assertTrue(tpl.get_design_config()["is_flattened"])
            objs = tpl.canvas_json["objects"]
            self.assertEqual(len([o for o in objs if o.get("type") == "textbox"]), 0)
            self.assertFalse(objs[0]["selectable"])
            self.assertTrue(objs[0]["locked"])

            # Verify reprocess_template_design_json(force_reocr=True) repairs legacy Template 55 structure
            tpl.default_data["template_mode"] = "editable"
            tpl.canvas_json = {
                "version": "5.3.0",
                "width": 350,
                "height": 350,
                "objects": [
                    {"type": "image", "src": tpl.preview_image.url, "selectable": True, "evented": True, "isBackgroundArt": True, "isFlattenedOriginal": True},
                    {"type": "textbox", "text": "YOU ARE INVITED", "left": 175, "top": 100, "width": 196, "fontSize": 10},
                ],
            }
            tpl.save()
            with patch("studio.template_builder.detect_image_text_regions", return_value=no_tesseract):
                reprocess_template_design_json(tpl, force_reocr=True)
            self.assertEqual(tpl.get_template_mode(), "flattened")
            self.assertEqual(len([o for o in tpl.canvas_json["objects"] if o.get("type") == "textbox"]), 0)







class ElementsLibraryAPITestCase(TestCase):
    def setUp(self):
        from .models import AssetCollection, AssetTag, DesignAsset, DesignCategory

        self.cat = DesignCategory.objects.create(name="Floral Elements", slug="floral-elements")
        self.tag = AssetTag.objects.create(name="Rose", slug="rose")
        self.asset = DesignAsset.objects.create(
            name="Red Rose Graphic",
            category=self.cat,
            asset_type="graphic",
            tags_text="rose, flower, red",
            color_palette="red",
            style="watercolor",
            is_trending=True,
            is_popular=True,
        )
        self.asset.tags.add(self.tag)
        self.collection = AssetCollection.objects.create(name="Pastel Floral Collection", is_featured=True)
        self.collection.assets.add(self.asset)

    def test_api_assets_tab_counts_and_filters(self):
        resp = self.client.get("/api/assets/?q=Rose&style=watercolor&color=red")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["tab_counts"].get("graphic"), 1)

    def test_api_asset_collections(self):
        resp = self.client.get("/api/assets/collections/")
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["asset_count"], 1)

    def test_api_asset_favorite_and_usage(self):
        resp = self.client.post(
            "/api/assets/favorite/",
            data='{"asset_id": %d}' % self.asset.id,
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["is_favorite"])

        resp_use = self.client.post(
            "/api/assets/usage/",
            data='{"asset_id": %d, "action": "add_to_canvas"}' % self.asset.id,
            content_type="application/json",
        )
        self.assertEqual(resp_use.status_code, 200)
        self.asset.refresh_from_db()
        self.assertEqual(self.asset.use_count, 1)

    def test_api_asset_suggestions(self):
        resp = self.client.get("/api/assets/suggestions/?q=Ro")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("Red Rose Graphic", resp.json()["suggestions"])

    def test_api_ai_generate_element(self):
        resp = self.client.post(
            "/api/ai/generate-element/",
            data='{"prompt": "Royal golden lotus", "style": "royal"}',
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["image_url"].endswith(".png"))
        self.assertTrue(data["is_transparent"])



class UniversalTemplatePipelineTestCase(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from .models import Category, InvitationTemplate

        User = get_user_model()
        self.staff = User.objects.create_user(username="staff_tester", password="pw", is_staff=True)
        self.cat = Category.objects.create(name="Wedding", slug="wedding")
        self.tpl = InvitationTemplate.objects.create(
            title="Test Editable Card",
            slug="test-editable-card",
            category=self.cat,
            canvas_width=800,
            canvas_height=1200,
            theme_color="#fbf6ee",
            canvas_json={
                "background": "#fbf6ee",
                "objects": [
                    {"type": "textbox", "text": "Rahul Weds Priya", "left": 100, "top": 200, "width": 400},
                ],
            },
        )

    def test_validate_template_composition_statuses(self):
        from .template_builder import validate_template_composition

        res = validate_template_composition(self.tpl)
        self.assertTrue(res["passed"])
        self.assertEqual(res["editability_status"], "Fully Editable")

        # No text layers (only shape) -> Requires Manual Review
        self.tpl.canvas_json = {
            "background": "#fbf6ee",
            "objects": [{"type": "rect", "left": 0, "top": 0, "width": 100, "height": 100}],
        }
        res_empty = validate_template_composition(self.tpl)
        self.assertEqual(res_empty["editability_status"], "Requires Manual Review")

        # Invalid dimensions -> Failed Processing
        self.tpl.canvas_width = 0
        res_fail = validate_template_composition(self.tpl)
        self.assertFalse(res_fail["passed"])
        self.assertEqual(res_fail["editability_status"], "Failed Processing")

    def test_api_reprocess_template_requires_staff(self):
        resp = self.client.post(f"/api/templates/{self.tpl.slug}/reprocess/")
        self.assertIn(resp.status_code, (302, 403))

        self.client.force_login(self.staff)
        resp_ok = self.client.post(
            f"/api/templates/{self.tpl.slug}/reprocess/",
            data='{"force_reocr": false}',
            content_type="application/json",
        )
        self.assertEqual(resp_ok.status_code, 200)
        data = resp_ok.json()
        self.assertTrue(data["ok"])
        self.assertIn(
            data["editability_status"],
            {"Fully Editable", "Partially Editable", "Requires Manual Review", "Failed Processing"},
        )
