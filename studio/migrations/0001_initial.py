# Generated initial migration
import django.conf
from django.db import migrations, models
import django.db.models.deletion

class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(django.conf.settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(name="Category", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("name", models.CharField(max_length=80, unique=True)), ("slug", models.SlugField(blank=True, max_length=100, unique=True)),
            ("description", models.CharField(blank=True, max_length=220)), ("icon", models.CharField(default="✦", max_length=30)),
            ("is_active", models.BooleanField(default=True)), ("sort_order", models.PositiveIntegerField(default=0)),
        ], options={"ordering": ["sort_order", "name"], "verbose_name_plural": "categories"}),
        migrations.CreateModel(name="InvitationTemplate", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("title", models.CharField(max_length=120)), ("slug", models.SlugField(blank=True, max_length=140, unique=True)),
            ("subtitle", models.CharField(blank=True, max_length=180)), ("description", models.TextField(blank=True)),
            ("preview_image", models.ImageField(blank=True, null=True, upload_to="templates/")),
            ("theme_color", models.CharField(default="#ead9c5", max_length=20)), ("text_color", models.CharField(default="#49382f", max_length=20)),
            ("font_family", models.CharField(default="Georgia", max_length=80)), ("is_premium", models.BooleanField(default=False)),
            ("is_active", models.BooleanField(default=True)), ("created_at", models.DateTimeField(auto_now_add=True)),
            ("category", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="templates", to="studio.category")),
        ], options={"ordering": ["category__sort_order", "title"]}),
        migrations.CreateModel(name="Invitation", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("title", models.CharField(default="My invitation", max_length=140)), ("host_names", models.CharField(blank=True, max_length=180)),
            ("event_date", models.CharField(blank=True, max_length=80)), ("event_time", models.CharField(blank=True, max_length=80)),
            ("venue", models.CharField(blank=True, max_length=240)), ("message", models.TextField(blank=True)),
            ("background_color", models.CharField(default="#f3e9dc", max_length=20)), ("text_color", models.CharField(default="#49382f", max_length=20)),
            ("font_family", models.CharField(default="Georgia", max_length=80)), ("photo", models.ImageField(blank=True, null=True, upload_to="invitations/")),
            ("updated_at", models.DateTimeField(auto_now=True)), ("created_at", models.DateTimeField(auto_now_add=True)),
            ("template", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to="studio.invitationtemplate")),
            ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="invitations", to=django.conf.settings.AUTH_USER_MODEL)),
        ], options={"ordering": ["-updated_at"]}),
    ]
