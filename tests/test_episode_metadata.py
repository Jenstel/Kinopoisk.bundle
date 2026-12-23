# -*- coding: utf-8 -*-
"""Run offline with: python -m unittest discover -s tests."""
from __future__ import unicode_literals

import datetime
import os
import sys
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHARED = os.path.join(ROOT, 'Contents', 'Libraries', 'Shared', 'kinoplex')


def load_module(name, path, dependencies):
    previous = dict((key, sys.modules.get(key)) for key in dependencies)
    sys.modules.update(dependencies)
    try:
        module = types.ModuleType(name)
        with open(path, 'rb') as source:
            exec(compile(source.read(), path, 'exec'), module.__dict__)
        return module
    finally:
        for key, value in previous.items():
            if value is None:
                del sys.modules[key]
            else:
                sys.modules[key] = value


class Object(object):
    def __init__(self, **values):
        self.__dict__.update(values)


class Registry(object):
    def add(self, *args):
        pass


class Validator(object):
    def __init__(self, **kwargs):
        pass

    def validate(self, document, schema):
        self.document = document
        self.errors = {}


class Scope(object):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def set_extra(self, *args):
        pass


base = load_module('episode_test_base', os.path.join(SHARED, 'sources', 'base.py'), {})
source_module = load_module('episode_test_source', os.path.join(SHARED, 'sources', 'kinopoisk.py'), {
    'base': base, 'guessit': Object(guessit=None)})
meta_module = load_module('episode_test_meta', os.path.join(SHARED, 'meta.py'), {
    'cerberus': Object(Validator=Validator, schema_registry=Registry()),
    'sentry_sdk': Object(configure_scope=Scope)})


class EpisodeMetadataTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.response = {}
        self.headers = {'X-Test': 'synthetic'}
        self.source = source_module.KinopoiskSource.__new__(source_module.KinopoiskSource)
        self.source.app = Object(agent_type='tv')
        self.source.conf = Object(api=Object(
            series='https://example.invalid/api/v2.2/films/%s/seasons', headers=self.headers))
        self.source.l = lambda *args: None
        self.source.api = Object(JSON=Object(ObjectFromURL=self.fetch))
        self.media = Object(seasons={'1': Object(episodes={'1': Object()}),
                                     '2': Object(episodes={'3': Object()})})
        self.metadata = {'id': '123', 'seasons': {}}

    def fetch(self, url, headers, follow_redirects=True):
        self.follow_redirects = follow_redirects
        self.calls.append((url, headers))
        return self.response

    def episode(self, season, number, **fields):
        result = {'seasonNumber': season, 'episodeNumber': number}
        result.update(fields)
        return result

    def test_last_season_partial_library_and_one_authenticated_request(self):
        self.response = {'total': 2, 'items': [
            {'number': 1, 'episodes': [self.episode(1, 1, nameRu='First')]},
            {'number': 2, 'episodes': [self.episode(2, 1, nameRu='Absent'),
                                     self.episode(2, 3, nameRu=None, nameEn='Last',
                                                  synopsis='Summary', releaseDate='2024-02-29')]},
            {'number': 3, 'episodes': [self.episode(3, 1, nameRu='Not in library')]}]}
        self.source.load_series(self.metadata, self.media)
        self.assertEqual(self.calls, [('https://example.invalid/api/v2.2/films/123/seasons', self.headers)])
        self.assertIs(self.calls[0][1], self.headers)
        self.assertEqual(self.metadata['seasons'], {
            '1': {'episodes': {'1': {'title': 'First'}}},
            '2': {'episodes': {'3': {'title': 'Last', 'summary': 'Summary',
                                    'originally_available_at': datetime.date(2024, 2, 29)}}}})

    def test_configured_key_is_scoped_and_does_not_mutate_shared_headers(self):
        self.headers['X-API-KEY'] = 'synthetic-default'
        self.source.api.Prefs = {'api_key': '  synthetic-configured  '}
        self.source.conf.api.series = 'https://kinopoiskapiunofficial.tech/api/v2.2/films/%s/seasons'
        self.source.load_series(self.metadata, self.media)
        self.assertEqual(self.calls[-1][1], {'X-Test': 'synthetic', 'X-API-KEY': 'synthetic-configured'})
        self.assertFalse(self.follow_redirects)
        self.assertIsNot(self.calls[-1][1], self.headers)
        self.assertEqual(self.headers['X-API-KEY'], 'synthetic-default')
        for link in ('https://kinopoiskapiunofficial.tech/api/v2.2/films/%s',
                     'https://example.invalid/api/v2.2/films/%s/seasons',
                     'https://kinopoiskapiunofficial.tech.example.invalid/api/v2.2/films/%s/seasons',
                     'http://kinopoiskapiunofficial.tech/api/v2.2/films/%s/seasons'):
            self.source.conf.api.series = link
            self.source.load_series(self.metadata, self.media)
            self.assertTrue(self.follow_redirects)
            self.assertIs(self.calls[-1][1], self.headers)
            self.assertEqual(self.calls[-1][1]['X-API-KEY'], 'synthetic-default')
        self.source.conf.api.series = 'https://kinopoiskapiunofficial.tech/api/v2.2/films/%s/seasons'
        self.source.make_request('https://kinopoiskapiunofficial.tech/api/v2.2/films/%s', '123')
        self.assertIs(self.calls[-1][1], self.headers)

    def test_empty_or_missing_preference_preserves_original_headers(self):
        self.source.conf.api.series = 'https://kinopoiskapiunofficial.tech/api/v2.2/films/%s/seasons'
        self.headers['X-API-KEY'] = 'synthetic-default'
        for prefs in ({}, {'api_key': ''}, {'api_key': '  '}, {'api_key': None}, {'api_key': 7}):
            self.source.api.Prefs = prefs
            self.source.load_series(self.metadata, self.media)
            self.assertIs(self.calls[-1][1], self.headers)
            self.assertEqual(self.headers['X-API-KEY'], 'synthetic-default')
        del self.source.api.Prefs
        self.source.load_series(self.metadata, self.media)
        self.assertIs(self.calls[-1][1], self.headers)

    def test_title_and_summary_whitespace_is_trimmed(self):
        self.response = {'items': [{'number': 1, 'episodes': [
            self.episode(1, 1, nameRu='  Title  ', synopsis='  Summary  ')]}]}
        self.source.load_series(self.metadata, self.media)
        self.assertEqual(self.metadata['seasons']['1']['episodes']['1'],
                         {'title': 'Title', 'summary': 'Summary'})

    def test_preserves_fields_and_ignores_invalid_dates(self):
        fields = {'title': 'Existing', 'summary': 'Existing summary',
                  'originally_available_at': datetime.date(2020, 1, 1), 'absolute_index': 8}
        self.metadata['seasons'] = {'1': {'episodes': {'1': dict(fields)}}}
        for date in (None, '', '2023-02-29', '2024-1-01', '2024-01-01 extra', 7):
            self.response = {'items': [{'number': 1, 'episodes': [
                self.episode(1, 1, nameRu=None, nameEn=None, synopsis=None, releaseDate=date)]}]}
            self.source.load_series(self.metadata, self.media)
            self.assertEqual(self.metadata['seasons']['1']['episodes']['1'], fields)

    def test_empty_and_malformed_payloads(self):
        payloads = (None, [], 'invalid', {}, {'items': None}, {'items': {}},
                    {'items': [None, {}, {'number': [], 'episodes': []},
                               {'number': 1, 'episodes': None},
                               {'number': 1, 'episodes': [None, {},
                                   self.episode(2, 1, nameRu='Wrong season'),
                                   self.episode(1, True, nameRu='Invalid number'),
                                   self.episode(1, 1.5, nameRu='Invalid number')]}]})
        for payload in payloads:
            self.response = payload
            self.source.load_series(self.metadata, self.media)
            self.assertEqual(self.metadata['seasons'], {})

    def test_title_fallback_and_valid_russian_title(self):
        for name_ru, name_en, expected in (('Russian', 'English', 'Russian'),
                                           ('', 'English', 'English'),
                                           ('   ', 'English', 'English'),
                                           (42, 'English', 'English')):
            self.response = {'items': [{'number': 1, 'episodes': [
                self.episode(1, 1, nameRu=name_ru, nameEn=name_en)]}]}
            self.source.load_series(self.metadata, self.media)
            self.assertEqual(self.metadata['seasons']['1']['episodes']['1']['title'], expected)

    def test_request_failure_preserves_metadata(self):
        def fail(*args, **kwargs):
            raise IOError('Synthetic offline failure')
        self.source.api.JSON.ObjectFromURL = fail
        self.source.l = type('Log', (), {
            '__call__': lambda self, *args: None,
            'Error': lambda self, *args, **kwargs: None})()
        self.source.load_series(self.metadata, self.media)
        self.assertEqual(self.metadata['seasons'], {})

    def test_integer_library_keys_and_specials(self):
        self.media.seasons = {0: Object(episodes={1: Object()})}
        self.response = {'items': [{'number': 0, 'episodes': [self.episode(0, 1, nameRu='Special')]}]}
        self.source.load_series(self.metadata, self.media)
        self.assertEqual(self.metadata['seasons'][0]['episodes'][1], {'title': 'Special'})

    def test_update_fetches_seasons_only_for_tv(self):
        for method in ('load_meta', 'load_distribution', 'load_staff', 'load_reviews',
                       'load_similar', 'load_gallery'):
            setattr(self.source, method, lambda metadata: None)
        self.source.app.agent_type = 'movie'
        self.source.update(self.metadata, self.media, 'en')
        self.assertEqual(self.calls, [])
        self.source.app.agent_type = 'tv'
        self.source.update(self.metadata, self.media, 'en')
        self.assertEqual(len(self.calls), 1)

    def test_metadata_writer_sets_summary_and_preserves_omitted_fields(self):
        episode = Object(title='Old title', summary='Old summary',
                         originally_available_at=datetime.date(2020, 1, 1), absolute_index=17)
        output = Object(attrs={'seasons': Object()}, seasons={'1': Object(episodes={'1': episode})},
                        roles=Object(clear=lambda: None))
        app = Object(agent_type='tv', trace=lambda *args: None,
                     api=Object(Prefs={}, Framework=Object(modelling=Object(attributes=Object(SetObject=type(None))))))
        self.response = {'items': [{'number': 1, 'episodes': [
            self.episode(1, 1, nameEn='New title', synopsis='New summary')]}]}
        self.source.load_series(self.metadata, self.media)
        meta_module.prepare_meta(self.metadata, output, app)
        self.assertEqual(episode.title, 'New title')
        self.assertEqual(episode.summary, 'New summary')
        self.assertEqual(episode.absolute_index, 17)
        self.assertEqual(episode.originally_available_at, datetime.date(2020, 1, 1))
        self.metadata['seasons']['1']['episodes']['1'] = {
            'originally_available_at': datetime.date(2024, 2, 29)}
        meta_module.prepare_meta(self.metadata, output, app)
        self.assertEqual(episode.originally_available_at, datetime.date(2024, 2, 29))
        self.assertEqual(episode.title, 'New title')

    def test_production_endpoint(self):
        path = os.path.join(SHARED, 'const.py')
        with open(path, 'r') as source:
            config = source.read()
        self.assertIn("config['kinopoisk']['api']['series'] = 'https://kinopoiskapiunofficial.tech/api/v2.2/films/%s/seasons'", config)
        self.assertNotIn('getKPSeriesList', config)


if __name__ == '__main__':
    unittest.main()
