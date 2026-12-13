import copy
import json

import pytest
from ruamel.yaml import YAML

from tkjsonyaml.comments import CommentStore
from tkjsonyaml.codec import dump_document, load_document


def load(text):
    return YAML(typ='rt').load(text)


def test_nested_comments_and_footer_round_trip():
    text = ('# header\nitems:\n  # first\n  - name: one # name\n'
            '  # second\n  - name: two\n# footer\n...\n# after end\n')
    store = CommentStore.from_yaml(text)
    assert store.before == 'header'
    assert store.get(('items', 0))[0] == 'first'
    assert store.get(('items', 0, 'name'))[1] == 'name'
    assert store.get(('items', 1))[0] == 'second'
    assert store.after == 'footer\nafter end'
    data = load(text)
    output = store.dump(data, {})
    assert load(output) == data
    again = CommentStore.from_yaml(output)
    assert again.get(('items', 0)) == store.get(('items', 0))
    assert again.get(('items', 0, 'name')) == store.get(('items', 0, 'name'))
    assert again.after == store.after
    assert output.index('...') < output.index('# footer')


def test_edit_plain_data_and_preserve_original():
    data = {'items': [{'name': 'abc#not-comment'}, {'name': 'two'}]}
    original = copy.deepcopy(data)
    store = CommentStore()
    store.before = 'header\n\nsecond'
    store.after = 'end'
    store.set(('items', 0), 'first\n\ncontinued', '')
    store.set(('items', 1, 'name'), '', 'edited')
    output = store.dump(data, {'indent': {'mapping': 2, 'sequence': 4, 'offset': 2}})
    assert load(output) == original == data
    assert '# first' not in json.dumps(data)
    parsed = CommentStore.from_yaml(output)
    assert parsed.before == store.before
    assert parsed.after == store.after
    assert parsed.get(('items', 0)) == ('first\n\ncontinued', '')
    assert parsed.get(('items', 1, 'name')) == ('', 'edited')


def test_scalar_root_footer_and_hash_string():
    text = '# heading\n"value # not comment" # inline\n...\n# footer\n'
    store = CommentStore.from_yaml(text)
    assert store.before == 'heading'
    assert store.get(()) == ('', 'inline')
    assert store.after == 'footer'
    output = store.dump(load_document(text, 'yaml'), {})
    assert load(output) == 'value # not comment'
    assert CommentStore.from_yaml(output).after == 'footer'
    assert CommentStore.from_yaml(output).get(()) == ('', 'inline')


def test_block_scalar_text_not_parsed_as_comments():
    text = 'body: | # note\n  # not a comment\n  hello # text\nnext: "# value"\n'
    store = CommentStore.from_yaml(text)
    assert store.get(('body',)) == ('', 'note')
    assert store.get(('next',)) == ('', '')
    output = store.dump(load(text), {})
    assert load(output) == load(text)
    assert CommentStore.from_yaml(output).get(('body',)) == ('', 'note')


def test_flow_comments_are_preserved_and_can_be_edited():
    text = 'items: [one, # first\n  two, # second\n  three] # all\n'
    store = CommentStore.from_yaml(text)
    assert store.get(('items', 0)) == ('', 'first')
    assert store.get(('items', 1)) == ('', 'second')
    assert store.get(('items',)) == ('', 'all')
    data = load(text)
    output = store.dump(data, {})
    assert load(output) == data
    parsed = CommentStore.from_yaml(output)
    assert parsed.get(('items', 0)) == ('', 'first')
    assert parsed.get(('items',)) == ('', 'all')
    assert data.fa.flow_style() is False
    assert data['items'].fa.flow_style() is True


def test_delete_reindexes_only_sequences():
    store = CommentStore()
    store.set(('a', 1), 'deleted', '')
    store.set(('a', 2, 'x'), 'shifted', '')
    store.set(('a', 3), '', 'later')
    store.set(('map', 2), 'integer key', '')
    store.delete(('a', 1), sequence=True)
    assert store.get(('a', 1, 'x')) == ('shifted', '')
    assert store.get(('a', 2)) == ('', 'later')
    store.delete(('map', 1), sequence=False)
    assert store.get(('map', 2)) == ('integer key', '')


def test_validation_and_no_mutation_of_ruamel_comments():
    text = '# header\na: 1 # original\n'
    data = load(text)
    store = CommentStore.from_yaml(text)
    store.set(('a',), '', 'changed')
    with pytest.raises(ValueError):
        store.set(('a',), '', 'two\nlines')
    with pytest.raises(ValueError, match='Unknown YAML option'):
        CommentStore().dump({}, {'bogus': True})
    output = store.dump(data, {})
    assert '# changed' in output
    assert '# original' not in output
    assert '# original' in CommentStore.from_yaml(text).dump(data, {})
    assert data.ca.items['a']


def test_hash_occurrences_and_block_scalar_document_marker():
    text = "a: '# same' # same\nbody: |\n  ...\n  # not a comment\n"
    store = CommentStore.from_yaml(text)
    assert store.get(('a',)) == ('', 'same')
    output = store.dump(load(text), {})
    assert load(output) == load(text)
    assert CommentStore.from_yaml(output).get(('a',)) == ('', 'same')
    assert not output.rstrip().endswith('...')


def test_reject_ambiguous_cases_instead_of_losing_comments():
    store = CommentStore()
    store.set(('a',), '', 'note')
    with pytest.raises(ValueError, match='Cannot place inline'):
        store.dump({'a': 1, 'b': 2}, {'default_flow_style': True})
    store.set(('missing',), 'note', '')
    with pytest.raises(ValueError, match='does not exist'):
        store.dump({'a': 1}, {})


def test_comments_on_sequence_mapping_item_and_first_key():
    data = {'items': [{'name': 'value'}]}
    store = CommentStore()
    store.set(('items', 0), 'before item', 'item inline')
    store.set(('items', 0, 'name'), 'before name', 'name inline')
    output = store.dump(data, {})
    assert load(output) == data
    parsed = CommentStore.from_yaml(output)
    assert parsed.get(('items', 0)) == ('before item', 'item inline')
    assert parsed.get(('items', 0, 'name')) == ('before name', 'name inline')


@pytest.mark.parametrize(
    ('data', 'path'),
    [({'a': 1}, ('a',)), ([{'a': 1}], (0,))],
)
def test_header_and_first_node_preceding_comment_remain_distinct(data, path):
    store = CommentStore()
    store.before = 'header'
    store.set(path, 'first node', '')
    output = store.dump(data, {})
    assert load(output) == data
    parsed = CommentStore.from_yaml(output)
    assert parsed.before == 'header'
    assert parsed.get(path) == ('first node', '')


def test_root_inline_comment_is_distinct_from_first_node():
    store = CommentStore()
    store.set((), '', 'document')
    store.set(('a',), '', 'value')
    output = store.dump({'a': 1}, {})
    parsed = CommentStore.from_yaml(output)
    assert parsed.get(()) == ('', 'document')
    assert parsed.get(('a',)) == ('', 'value')


def test_inline_comment_on_wrapped_scalar():
    data = {'value': 'a long value ' * 30}
    store = CommentStore()
    store.set(('value',), '', 'note')
    output = store.dump(data, {})
    assert load(output) == data
    assert CommentStore.from_yaml(output).get(('value',)) == ('', 'note')


def test_inline_comments_on_successive_containers_are_distinct():
    data = {'first': {'x': 1}, 'second': [{'x': 2}, {'x': 3}]}
    store = CommentStore()
    paths = [('first',), ('second',), ('second', 0), ('second', 1)]
    for index, path in enumerate(paths):
        store.set(path, '', f'comment {index}')
    output = store.dump(data, {})
    assert load(output) == data
    parsed = CommentStore.from_yaml(output)
    for index, path in enumerate(paths):
        assert parsed.get(path) == ('', f'comment {index}')


def test_inline_comments_after_nested_dedent_are_distinct():
    data = [{'first': [True], 'second': {'x': True}}]
    store = CommentStore()
    store.set((0, 'first'), '', 'first')
    store.set((0, 'second'), '', 'second')
    output = store.dump(data, {})
    assert load(output) == data
    parsed = CommentStore.from_yaml(output)
    assert parsed.get((0, 'first')) == ('', 'first')
    assert parsed.get((0, 'second')) == ('', 'second')


@pytest.mark.parametrize('text', [
    'a: &shared [1, 2]\nb: *shared\n',
    'base: &base {a: 1}\nitem: {<<: *base, b: 2}\n',
    '? [complex, key]\n: value\n',
    'recursive: &a [*a]\n',
])
def test_comment_free_yaml_delegates_to_core(text):
    data = load(text)
    options = {'indent': 4}
    assert CommentStore.from_yaml(text).dump(data, options) == dump_document(
        data, 'yaml', yaml_options=options)


def test_empty_store_delegates_even_for_recursive_or_commented_data():
    recursive = []
    recursive.append(recursive)
    assert CommentStore().dump(recursive, {}) == dump_document(recursive, 'yaml', yaml_options={})
    store = CommentStore()
    store.before = 'recursive'
    assert store.dump(recursive, {}) == '# recursive\n' + dump_document(recursive, 'yaml', yaml_options={})
    data = load('a: 1 # original\n')
    assert CommentStore().dump(data, {}) == dump_document(data, 'yaml', yaml_options={})


def test_empty_comments_round_trip_and_can_be_edited():
    text = '#\na: 1 #\n#\nb: 2\n...\n#\n'
    store = CommentStore.from_yaml(text)
    assert store.before == store.after == ''
    assert store.before_present and store.after_present
    assert store.get(('a',)) == store.get(('b',)) == ('', '')
    assert store.has(('a',)) == (False, True)
    assert store.has(('b',)) == (True, False)
    assert store.has(('missing',)) == (False, False)
    output = store.dump(load(text), {})
    parsed = CommentStore.from_yaml(output)
    assert parsed.before_present and parsed.after_present
    assert parsed.has(('a',)) == (False, True)
    assert parsed.has(('b',)) == (True, False)
    store.set(('a',), '', '')
    store.set(('b',), '', '', inline_present=True)
    parsed = CommentStore.from_yaml(store.dump(load(text), {}))
    assert parsed.has(('a',)) == (False, False)
    assert parsed.has(('b',)) == (False, True)


def test_removing_last_comment_does_not_restore_ruamel_metadata():
    text = 'a: 1 # original\n'
    data = load(text)
    store = CommentStore.from_yaml(text)
    store.set(('a',), '', '')
    assert '# original' not in store.dump(data, {})
    assert data.ca.items['a']


def test_alias_comments_stay_on_alias_not_anchor():
    text = 'base: &shared {a: 1} # definition\ncopy: *shared # alias\n'
    data = load(text)
    store = CommentStore.from_yaml(text)
    assert store.get(('base',)) == ('', 'definition')
    assert store.get(('copy',)) == ('', 'alias')
    output = store.dump(data, {})
    parsed = CommentStore.from_yaml(output)
    assert parsed.get(('base',)) == ('', 'definition')
    assert parsed.get(('copy',)) == ('', 'alias')
    restored = load(output)
    assert restored['base'] is restored['copy']
    assert data['base'] is data['copy']


def test_merge_comments_and_alias_identity_are_preserved():
    text = ('defaults: &defaults\n  a: 1 # default\nitem:\n'
            '  <<: *defaults # merge\n  b: 2 # explicit\n')
    data = load(text)
    store = CommentStore.from_yaml(text)
    assert store.get(('item', '<<')) == ('', 'merge')
    store.set(('item', 'b'), '', 'changed')
    output = store.dump(data, {})
    parsed = CommentStore.from_yaml(output)
    assert parsed.get(('defaults', 'a')) == ('', 'default')
    assert parsed.get(('item', '<<')) == ('', 'merge')
    assert parsed.get(('item', 'b')) == ('', 'changed')
    restored = load(output)
    assert restored['item'].merge[0] is restored['defaults']
    assert list(restored['item'].non_merged_items()) == [('b', 2)]
    assert data['item'].merge[0] is data['defaults']
    assert store.get(('item', 'b')) == ('', 'changed')


def test_merge_sequence_comment_and_shared_anchors():
    text = ('one: &one {x: 1}\ntwo: &two {y: 2}\nitem:\n'
            '  <<: [*one, *two] # merged\n  z: 3\n')
    data = load(text)
    store = CommentStore.from_yaml(text)
    assert store.get(('item', '<<')) == ('', 'merged')
    output = store.dump(data, {})
    assert CommentStore.from_yaml(output).get(('item', '<<')) == ('', 'merged')
    restored = load(output)
    assert restored['item'].merge[0] is restored['one']
    assert restored['item'].merge[1] is restored['two']
