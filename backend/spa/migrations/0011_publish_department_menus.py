from django.db import migrations


MENUS = {
    'barber': (
        ('Signature Fade', 'A clean taper or skin fade with a sharp finish.', 40, '1500.00'),
        ('Haircut & Beard', 'A tailored cut, beard trim and hot towel finish.', 55, '2100.00'),
        ('Beard Shape & Trim', 'Shape the beard and refine the neckline.', 25, '800.00'),
    ),
    'nails': (
        ('Gloss Gel Manicure', 'Nail shaping, cuticle care and a glossy gel colour.', 55, '1800.00'),
        ('Gel Extensions & Nail Art', 'A full gel set with simple art and your preferred shape.', 90, '3200.00'),
        ('Gel Removal & Care', 'Gentle product removal with a tidy, natural finish.', 35, '950.00'),
    ),
    'salon': (
        ('Knotless Braids', 'Neat, lightweight medium knotless braids.', 180, '4500.00'),
        ('Silk Press & Finish', 'A wash, heat protection and a smooth finish.', 100, '3200.00'),
        ('Colour Consultation', 'Discuss your colour goal, hair history and a tailored quote.', 30, '1000.00'),
        ('Colour & Finish', 'Application, processing, rinse and a styled finish.', 105, '5800.00'),
    ),
}


def publish_menus(apps, schema_editor):
    alias = schema_editor.connection.alias
    services = apps.get_model('spa', 'Service').objects.using(alias)
    addons = apps.get_model('spa', 'ServiceAddon').objects.using(alias)
    locations = list(
        apps.get_model('spa', 'Location').objects.using(alias)
        .filter(is_active=True).order_by('pk').values_list('pk', flat=True)[:2]
    )
    location_id = locations[0] if len(locations) == 1 else None

    for department, menu in MENUS.items():
        for name, description, duration, price in menu:
            if services.filter(department=department, name__iexact=name).exists():
                continue

            stages = []
            if name == 'Colour & Finish':
                stages = [
                    {'name': 'Colour application', 'minutes': 25, 'processing': False},
                    {'name': 'Processing', 'minutes': 45, 'processing': True},
                    {'name': 'Rinse and style', 'minutes': 35, 'processing': False},
                ]
            service = services.create(
                department=department,
                name=name,
                description=description,
                duration=duration,
                price=price,
                stages=stages,
                cleanup_buffer=15 if stages else 10,
                deposit_percent=30 if stages else 25,
                location_id=location_id,
            )
            if name == 'Gloss Gel Manicure':
                addons.bulk_create([
                    addons.model(service_id=service.pk, name='Simple nail art', price='400.00', duration=15),
                    addons.model(service_id=service.pk, name='Existing gel removal', price='650.00', duration=25),
                ])


class Migration(migrations.Migration):
    dependencies = [('spa', '0010_checkout_receipt_lines')]

    # Published services may have acquired appointments by the time of a rollback.
    operations = [migrations.RunPython(publish_menus, migrations.RunPython.noop)]
