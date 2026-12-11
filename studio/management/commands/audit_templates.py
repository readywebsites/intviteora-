import csv

from django.core.management.base import BaseCommand

from studio.models import InvitationTemplate


class Command(BaseCommand):
    help = "Report editable readiness for every active invitation template as CSV."

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            help="Optional CSV output path. By default, write the report to stdout.",
        )

    def handle(self, *args, **options):
        columns = (
            "Template Name",
            "Template ID",
            "Category",
            "Preview Image Available",
            "Editable Design JSON Available",
            "Assets Available",
            "Editor Loading Status",
        )
        output_path = options.get("output")
        if output_path:
            with open(output_path, "w", newline="", encoding="utf-8") as report:
                stats = self._write_report(report, columns)
            self.stdout.write(
                self.style.SUCCESS(
                    f"Template audit written to {output_path} "
                    f"(active={stats['total']}, ready_fabric={stats['ready_fabric']}, "
                    f"ready_procedural={stats['ready_procedural']}, incomplete={stats['incomplete']}, "
                    f"preview_without_editable_json={len(stats['preview_no_json'])})"
                )
            )
            if stats["preview_no_json"]:
                self.stdout.write(
                    "Templates with preview image but no editable Fabric JSON: "
                    + ", ".join(f"{t['title']} (ID {t['id']})" for t in stats["preview_no_json"])
                )
            return
        self._write_report(self.stdout, columns)

    @staticmethod
    def _write_report(output, columns):
        writer = csv.writer(output)
        writer.writerow(columns)
        templates = InvitationTemplate.objects.filter(is_active=True).select_related("category")
        stats = {
            "total": 0,
            "ready_fabric": 0,
            "ready_procedural": 0,
            "incomplete": 0,
            "preview_no_json": [],
        }
        for template in templates:
            has_preview = template.has_preview_available()
            has_json = template.has_editable_design_json()
            has_assets = template.has_available_assets()
            status = template.editor_readiness_status()

            stats["total"] += 1
            if not template.is_editor_ready():
                stats["incomplete"] += 1
            elif has_json:
                stats["ready_fabric"] += 1
            else:
                stats["ready_procedural"] += 1
            if has_preview and not has_json:
                stats["preview_no_json"].append({"id": template.id, "title": template.title})

            writer.writerow(
                (
                    template.title,
                    template.id,
                    template.category.name,
                    "Yes" if has_preview else "No",
                    "Yes" if has_json else "No",
                    "Yes" if has_assets else "No",
                    status,
                )
            )
        return stats
