"""Backup → restore → keep working (#222, inventory #4).

`test_backup_restore.py` checks that a restored library reads as it was. This flow goes on from there: the restored
library takes writes. A base edit still reaches its variant, a new import saves beside the old ones, and search
follows both.
"""

from fastapi.testclient import TestClient
from flows import edit_line, form_line, get, ingredient, post, put, review_body, search, texts

from recipeasy import backup, instance_lock
from recipeasy.main import create_app


def test_a_restored_library_takes_edits_and_new_imports(client, data_dir, tmp_path, monkeypatch):
    # Before: crumble (oats 120 g, butter 80 g) with a variant that doubles the oats; one typed import saved.
    oats = ingredient(client, 'Test rolled oats')
    butter = ingredient(client, 'Test salted butter')
    crumble = post(
        client,
        '/api/recipes',
        {
            'title': 'Invented crumble',
            'lines': [
                {'ingredient_id': oats['id'], 'quantity_text': '120 g', 'unit': 'g'},
                {'ingredient_id': butter['id'], 'quantity_text': '80 g', 'unit': 'g'},
            ],
        },
    )
    oats_line, butter_line = (line['id'] for line in crumble['lines'])
    variant = post(
        client,
        f'/api/recipes/{crumble["id"]}/variants',
        {'name': 'Oaty', 'operations': [{'op': 'rescale_line', 'line_id': oats_line, 'factor': 2}]},
    )
    backups = tmp_path / 'backups'
    backups.mkdir()
    # `recipeasy-backup`, as the nightly task runs it; same drive allowed, a temp dir being on the data's drive.
    monkeypatch.setenv('RECIPEASY_BACKUP_ALLOW_SAME_DEVICE', '1')
    assert backup.backup_main(['--data-dir', str(data_dir), '--backup-dir', str(backups)]) == 0
    snapshot = (backups / 'latest.txt').read_text(encoding='utf-8').strip()
    restored = tmp_path / 'restored'
    # While a server holds the dir to restore into (#368), the restore is refused and the dir left alone.
    monkeypatch.setattr(instance_lock, 'WAIT_S', 0)
    with instance_lock.hold(restored):
        assert backup.restore_main([str(backups / snapshot), '--data-dir', str(restored)]) == 1
    assert not restored.exists()

    # Stopped, it restores.
    assert backup.restore_main([str(backups / snapshot), '--data-dir', str(restored)]) == 0

    with TestClient(create_app(data_dir=restored)) as again:
        # Edit the restored base: butter 80 → 100 g, with the revision it was restored at.
        stored = get(again, f'/api/recipes/{crumble["id"]}')
        assert stored['revision'] == crumble['revision']
        body = edit_line(stored, butter_line, quantity_text='100 g') | {'expected_revision': stored['revision']}
        put(again, f'/api/recipes/{crumble["id"]}', body)
        # The variant follows: oats 120 g x 2 = 240 g, butter 100 g from the base.
        view = get(again, f'/api/recipes/{crumble["id"]}/variants/{variant["id"]}/view', units='as_entered')
        assert texts(view) == [('Test rolled oats', '240 g'), ('Test salted butter', '100 g')]
        # A new typed import, saved in the restored library.
        job = post(
            again,
            '/api/imports/text',
            {'text': 'Invented oat milk\n\nIngredients\n100 g oats\n\nMethod\nBlend and strain.\n'},
        )
        [oat_line] = job['draft']['lines']
        saved = post(
            again,
            f'/api/imports/{job["id"]}/save',
            review_body(job['draft'], [form_line(oat_line, ingredient_id=oats['id'])]),
        )
        view = get(again, f'/api/recipes/{saved["id"]}/view', units='as_entered')
        assert texts(view) == [('Test rolled oats', '100 g')]
        # Every title matches; the order is search's ranking, not what this flow checks.
        assert sorted(search(again, 'invented'), key=lambda hit: (hit[0], hit[1] or '')) == [
            ('Invented crumble', None),
            ('Invented crumble', 'Oaty'),
            ('Invented oat milk', None),
        ]
    # The library backed up is untouched by what happened in the restored one.
    assert get(client, f'/api/recipes/{crumble["id"]}')['lines'][1]['quantity'] == 80
