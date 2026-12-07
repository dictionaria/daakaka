import re
import pathlib

from pydictionaria.dataset import Dataset as BaseDataset
from pydictionaria.sfm_lib import Entry

PC_PATTERN = re.compile(r'illustrations/(?P<stem>[^.]+)\.txt')
GE_PATTERN = re.compile(r'\$(?P<term>[a-z1-3][a-z]*)')


def preprocess(entry):
    new = Entry()
    has_de = bool(entry.get('de'))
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


class Dataset(BaseDataset):
    dir = pathlib.Path(__file__).parent
    id = "daakaka"

    def cmd_makecldf(self, args):
        with self.cldf_log() as cldf_log:
            tables = self.process_sfm(self.get_sfm(preprocessor=preprocess), cldf_log)
            tables.media = list(self.media_catalog.iter_media_rows(self.md.language.id))
            self.media_catalog.add_derived_media_references(tables.senses)

            self.make_schema(args.writer.cldf, tables)

            tables.ensure_required_columns(args.writer.cldf, cldf_log)
            tables.remove_senseless_entries(cldf_log)

        self.add_properties(args.writer.cldf)

        args.writer.objects['LanguageTable'] = [self.md.language_row()]
        tables.write(args.writer)
