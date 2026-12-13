import json

from recipeasy import openapi


def test_dump_writes_the_schema_with_the_api_paths(tmp_path):
    target = tmp_path / 'openapi.json'
    openapi.main([str(target)])
    schema = json.loads(target.read_text(encoding='utf-8'))
    assert schema['info']['title'] == 'Recipeasy'
    assert '/api/health' in schema['paths']
    assert '/api/ingredients' in schema['paths']


def test_dump_is_byte_stable(tmp_path):
    # CI regenerates the client and diffs it, so two dumps must be identical, newline-terminated text.
    first, second = tmp_path / 'a.json', tmp_path / 'b.json'
    openapi.main([str(first)])
    openapi.main([str(second)])
    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes().endswith(b'}\n')
    assert b'\r\n' not in first.read_bytes()


def test_dump_does_not_touch_the_data_dir(tmp_path):
    # Dumping the schema must not create or migrate a database in the configured data dir.
    openapi.main([str(tmp_path / 'openapi.json')])
    assert not (tmp_path / 'data').exists()


def test_dump_to_stdout(capsys):
    openapi.main([])
    assert json.loads(capsys.readouterr().out)['info']['title'] == 'Recipeasy'


def _operation_ids() -> list[str]:
    schema = json.loads(openapi.schema_json())
    return [op['operationId'] for path in schema['paths'].values() for op in path.values()]


def test_operation_ids_are_the_route_function_names():
    # The web client names its functions and hooks after these, e.g. listIngredients / useListIngredients.
    ids = _operation_ids()
    assert 'health' in ids
    assert 'list_ingredients' in ids
    assert 'delete_category' in ids


def test_operation_ids_are_unique():
    # Route function names double as operation ids, so two routes must not share a function name.
    ids = _operation_ids()
    assert len(ids) == len(set(ids))
