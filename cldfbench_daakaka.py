import re
import shutil
import pathlib
import mimetypes
import urllib.request
from collections import ChainMap

from clldutils.path import md5
from pydictionaria.sfm_lib import Database as SFM, Entry
from pydictionaria import sfm2cldf

from cldfbench import CLDFSpec, Dataset as BaseDataset

PC_PATTERN = re.compile(r'illustrations/(?P<stem>[^.]+)\.txt')
GE_PATTERN = re.compile(r'\$(?P<term>[a-z1-3][a-z]*)')


def _download(oid, bsid, target, md5sum=None):
    if (md5sum and target.exists() and md5(target) != md5sum) or (not target.exists()):
        url = f'https://cdstar.eva.mpg.de/bitstreams/{oid}/{bsid}'
        print(url)
        urllib.request.urlretrieve(url, target)


def download(d, md5sum, spec):
    for key in {'original', 'thumbnail', 'web'}:
        tdir = d / spec['objid']
        tdir.mkdir(exist_ok=True, parents=True)
        fname = spec[key]
        if fname:
            _download(
                spec['objid'], fname, tdir / fname, md5sum=md5sum if key == 'original' else None)


def preprocess(entry):
    new = Entry()
    has_de = bool(entry.get('de'))
    if entry.get('dnp'):
        pass
    for i, (marker, content) in enumerate(entry):
        if marker == 'sn':
            has_de = False
        if marker == 'pc':
            content = PC_PATTERN.sub(lambda m: m.group('stem') + '.png', content)
        if marker == 'ge' and not has_de:
            new.append(('de', content))
        #    content = GE_PATTERN.sub(lambda m: m.group('term').upper(), content)
        new.append((marker, content))

    return new


def authors_string(authors):
    def is_primary(a):
        return not isinstance(a, dict) or a.get('primary', True)

    primary = ' and '.join(
        a['name'] if isinstance(a, dict) else a
        for a in authors
        if is_primary(a))
    secondary = ' and '.join(
        a['name']
        for a in authors
        if not is_primary(a))
    if primary and secondary:
        return '{} with {}'.format(primary, secondary)
    else:
        return primary or secondary


class Dataset(BaseDataset):
    dir = pathlib.Path(__file__).parent
    id = "daakaka"

    def cldf_specs(self):  # A dataset must declare all CLDF sets it creates.
        return CLDFSpec(
            dir=self.cldf_dir,
            module='Dictionary',
            metadata_fname='cldf-metadata.json')

    def cmd_download(self, args):
        """
        download the media from cdstar to raw/media
        """
        for md5sum, spec in self.etc_dir.read_json('cdstar.json').items():
            download(self.raw_dir / 'media', md5sum, spec)

    def cmd_makecldf(self, args):
        # read data

        md = self.etc_dir.read_json('md.json')
        properties = md.get('properties') or {}
        language_name = md['language']['name']
        isocode = md['language']['isocode']
        language_id = md['language']['isocode']
        glottocode = md['language']['glottocode']

        marker_map = ChainMap(
            properties.get('marker_map') or {},
            sfm2cldf.DEFAULT_MARKER_MAP)
        entry_sep = properties.get('entry_sep') or sfm2cldf.DEFAULT_ENTRY_SEP
        sfm = SFM(
            self.raw_dir / 'db.sfm',
            marker_map=marker_map,
            entry_sep=entry_sep)

        examples = sfm2cldf.load_examples(self.raw_dir / 'examples.sfm')

        media_catalog = self.etc_dir.read_json('cdstar.json')

        # preprocessing

        sfm.visit(preprocess)

        # processing

        with open(self.dir / 'cldf.log', 'w', encoding='utf-8') as log_file:
            log_name = '%s.cldf' % language_id
            cldf_log = sfm2cldf.make_log(log_name, log_file)

            entries, senses, examples, media = sfm2cldf.process_dataset(
                self.id, language_id, properties,
                sfm, examples, media_catalog=media_catalog,
                glosses_path=self.raw_dir / 'glosses.flextext',
                examples_log_path=self.dir / 'examples.log',
                glosses_log_path=self.dir / 'glosses.log',
                cldf_log=cldf_log)

            # postprocess
            media = list(self.iter_media(media))

            # cldf schema

            sfm2cldf.make_cldf_schema(
                args.writer.cldf, properties,
                entries, senses, examples, media)

            sfm2cldf.attach_column_titles(args.writer.cldf, properties)

            print(file=log_file)

            entries = sfm2cldf.ensure_required_columns(
                args.writer.cldf, 'EntryTable', entries, cldf_log)
            senses = sfm2cldf.ensure_required_columns(
                args.writer.cldf, 'SenseTable', senses, cldf_log)
            examples = sfm2cldf.ensure_required_columns(
                args.writer.cldf, 'ExampleTable', examples, cldf_log)
            media = sfm2cldf.ensure_required_columns(
                args.writer.cldf, 'media.csv', media, cldf_log)

            entries = sfm2cldf.remove_senseless_entries(
                senses, entries, cldf_log)

        # output

        args.writer.cldf.properties['dc:creator'] = authors_string(
            md.get('authors') or ())

        language = {
            'ID': language_id,
            'Name': language_name,
            'ISO639P3code': isocode,
            'Glottocode': glottocode,
        }
        args.writer.objects['LanguageTable'] = [language]

        args.writer.objects['EntryTable'] = entries
        args.writer.objects['SenseTable'] = senses
        args.writer.objects['ExampleTable'] = examples
        args.writer.objects['media.csv'] = media

    def iter_media(self, media):
        """
        Yield rows for MediaTable.

        - Copy from raw/media to cldf/media,
        - add items for thumbnail and web scale
        - adapt Download_URL to local file url.
        """
        def _make_item(p):
            return dict(
                ID=md5(p),
                Name=p.name,
                Description='Copyright by Tio Bang',
                Media_Type=mimetypes.guess_type(p.name)[0],
                Download_URL=f'{p.relative_to(self.cldf_dir)}',
                Language_ID='bpa',
                size=p.stat().st_size,
            )

        for item in media:
            comps = item['Download_URL'].unsplit().split('/')
            objid = comps[-2]
            fname = comps[-1]
            p = self.raw_dir / 'media' / objid / fname
            assert p.exists()
            target = self.cldf_dir / 'media' / objid / fname
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy(p, target)
            yield _make_item(target)

            for name in ['thumbnail', 'web']:
                p = p.parent / f'{name}.jpg'
                if p.exists():
                    target = self.cldf_dir / 'media' / objid / p.name
                    target.parent.mkdir(exist_ok=True, parents=True)
                    shutil.copy(p, target)
                    yield _make_item(target)
