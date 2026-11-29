"""Validate local skill frontmatter, links and JSON without external packages."""
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]

def frontmatter(path):
    return path.read_text(encoding='utf-8').split('---', 2)[1]

def description(path):
    """Return the description as a loader reads it: a folded block joins its lines with spaces."""
    lines = frontmatter(path).splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith('description:'))
    value = lines[start].split(':', 1)[1].strip()
    if value[:1] not in ('>', '|'):
        return value.strip('"\'')
    block = []
    for line in lines[start + 1:]:
        if line.strip() and not line.startswith(' '):
            break
        block.append(line.strip())
    return ' '.join(part for part in block if part)

def local_links(path):
    """Yield (link, target file, anchor) for every package-local link in one Markdown file."""
    for link in re.findall(r'\[[^\]]*\]\(([^)]+)\)', path.read_text(encoding='utf-8')):
        if '://' in link:
            continue
        name, _, anchor = link.partition('#')
        yield link, (path.parent / unquote(name)).resolve() if name else path.resolve(), unquote(anchor)

def anchors(path):
    """Return the GitHub-style heading anchors of one Markdown file."""
    found, seen, fenced = set(), {}, False
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.lstrip().startswith('```'):
            fenced = not fenced
        match = None if fenced else re.match(r'#{1,6}\s+(.*?)\s*$', line)
        if not match:
            continue
        title = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', match.group(1))
        slug = re.sub(r'[^\w\- ]', '', title.lower()).replace(' ', '-')
        count = seen.get(slug, 0)
        seen[slug] = count + 1
        found.add(f'{slug}-{count}' if count else slug)
    return found

class PackageTests(unittest.TestCase):
    def test_seven_skill_entries_with_matching_names(self):
        entries = list(ROOT.rglob('SKILL.md'))
        self.assertEqual(len(entries), 7)
        self.assertEqual({p.parent.name for p in entries},
                         {'vibe', 'grill', 'design', 'plan', 'build', 'review', 'release'})
        self.assertEqual({p.relative_to(ROOT).as_posix() for p in entries},
                         {'SKILL.md', *(f'skills/{name}/SKILL.md' for name in
                          ('grill', 'design', 'plan', 'build', 'review', 'release'))})
        self.assertEqual(ROOT.name, 'vibe')
        for p in entries:
            text = p.read_text(encoding='utf-8')
            self.assertTrue(text.startswith('---\n'), p)
            head = text.split('---', 2)[1]
            # The checkout directory stays `vibe` until the GitHub repo is renamed;
            # the public skill id on the root entry is `vibe-coding`.
            expected = 'vibe-coding' if p.parent == ROOT else p.parent.name
            self.assertIn(f'name: {expected}', head, p)
            self.assertRegex(head, r'(?m)^description: .+', p)

    def test_all_local_markdown_links_exist_and_stay_in_package(self):
        for p in ROOT.rglob('*.md'):
            for link, target, _ in local_links(p):
                self.assertTrue(target.is_relative_to(ROOT.resolve()), (p, link))
                self.assertTrue(target.exists(), (p, link))

    def test_markdown_anchors_point_at_real_headings(self):
        for p in ROOT.rglob('*.md'):
            for link, target, anchor in local_links(p):
                if anchor and target.suffix == '.md' and target.is_file():
                    self.assertIn(anchor.lower(), anchors(target), (p, link))

    def test_every_reference_template_and_stage_is_reachable_from_the_root_skill(self):
        reached, queue = set(), [(ROOT / 'SKILL.md').resolve()]
        while queue:
            current = queue.pop()
            if current in reached:
                continue
            reached.add(current)
            if current.suffix == '.md' and current.is_file():
                queue.extend(target for _, target, _ in local_links(current))
        expected = [p for folder in ('references', 'templates') for p in (ROOT / folder).iterdir() if p.is_file()]
        expected += (ROOT / 'skills').glob('*/SKILL.md')
        self.assertEqual([p.relative_to(ROOT).as_posix() for p in expected if p.resolve() not in reached], [])

    def test_descriptions_and_names_fit_the_loader_limits(self):
        for p in ROOT.rglob('SKILL.md'):
            text = description(p)
            self.assertTrue(text, p)
            self.assertLessEqual(len(text), 1024, p)
            name = re.search(r'(?m)^name: ([a-z0-9]+(?:-[a-z0-9]+)*)$', frontmatter(p)).group(1)
            self.assertLessEqual(len(name), 64, p)
            self.assertRegex(p.parent.name, r'^[a-z0-9]+(-[a-z0-9]+)*$', p)
            self.assertLessEqual(len(p.parent.name), 64, p)

    def test_root_version_heads_the_changelog(self):
        version = re.search(r'(?m)^\s*version: "([^"]+)"', frontmatter(ROOT / 'SKILL.md')).group(1)
        newest = re.search(r'(?m)^## (\S+)', (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')).group(1)
        self.assertEqual(newest, version)

    def test_cli_reference_covers_every_subcommand(self):
        text = (ROOT / 'references/protocol-cli.md').read_text(encoding='utf-8')
        sections = dict(re.findall(r'(?ms)^## (\w+\.py)\n(.*?)(?=^## |\Z)', text))
        for script in sorted((ROOT / 'scripts').glob('*.py')):
            usage = subprocess.run([sys.executable, '-B', str(script), '--help'],
                                   capture_output=True, text=True, encoding='utf-8', check=True).stdout
            for command in re.search(r'\{([a-z_,]+)\}', usage).group(1).split(','):
                self.assertRegex(sections.get(script.name, ''), rf'(?<![a-z_]){command}(?![a-z_])',
                                 (script.name, command))

    def test_json_templates_parse(self):
        for p in (ROOT / 'templates').glob('*.json'):
            self.assertIsInstance(json.loads(p.read_text(encoding='utf-8')), dict, p)

    def test_review_template_cannot_be_used_as_pass(self):
        data = json.loads((ROOT / 'templates/review.json').read_text(encoding='utf-8'))
        self.assertFalse(data['completed'])
        self.assertEqual(data['verdict'], 'blocked')

    def test_new_templates_require_design_proof_and_project_rules(self):
        templates = ROOT / 'templates'
        design = json.loads((templates / 'design.json').read_text(encoding='utf-8'))
        plan = json.loads((templates / 'plan.json').read_text(encoding='utf-8'))
        checks = {item['id']: item for item in design['checks']}
        self.assertTrue(checks)
        self.assertEqual(set(checks), {ident for task in plan['tasks'] for ident in task['design_checks']})
        self.assertTrue(any(rule['path'] == 'AGENTS.md' for rule in plan['project_rules']))
        for rule in plan['project_rules']:
            self.assertNotEqual(rule['path'], rule['snapshot']['path'])
        for name in ('self-check', 'final-check', 'host-run'):
            evidence = json.loads((templates / (name + '.json')).read_text(encoding='utf-8'))
            self.assertEqual(set(checks), {item['id'] for item in evidence['design_checks']}, name)
            for item in evidence['design_checks']:
                self.assertEqual(item['result'], 'blocked', name)
                self.assertEqual(item['reference'], checks[item['id']]['reference'], name)
                self.assertTrue(item['observed'], name)
                self.assertIn('artifact', item, name)

    def test_dispatch_template_and_behavior_scenarios_have_real_boundaries(self):
        plan = json.loads((ROOT / 'templates/plan.json').read_text(encoding='utf-8'))
        for task in plan['tasks']:
            execution = task['execution']
            self.assertTrue(execution['scope'])
            self.assertIsInstance(execution['prerequisites'], list)
            self.assertEqual(set(task['acceptance']), {ident for row in execution['checks'] for ident in row['acceptance']})
            for row in execution['checks']:
                self.assertTrue(row['action'])
                self.assertTrue(row['expected'])
                self.assertTrue(row['failure_signal'])
        scenarios = json.loads((ROOT / 'evals/scenarios.json').read_text(encoding='utf-8'))['scenarios']
        self.assertEqual(len(scenarios), len({row['id'] for row in scenarios}))
        self.assertIn('ready-positive', {row['id'] for row in scenarios})
        for row in scenarios:
            self.assertTrue(row['inputs'])
            self.assertTrue(row['task'])
            self.assertTrue(row['observe'])
            self.assertTrue(row['stop'])

if __name__ == '__main__':
    unittest.main()
