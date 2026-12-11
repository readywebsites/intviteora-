from django.core.management.base import BaseCommand
from studio.seed_assets import sync_assets_and_fonts
from studio.seed_data import sync_seed_data


class Command(BaseCommand):
    help = "Seed all Inviteora categories, templates, searchable assets, and fonts."

    def handle(self, *args, **options):
        sync_seed_data(force=True)
        sync_assets_and_fonts(force=True)
        self.stdout.write(
            self.style.SUCCESS("Successfully seeded Inviteora templates, searchable assets, and fonts.")
        )
