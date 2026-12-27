import test from 'node:test';
import assert from 'node:assert/strict';
import { getSafeUrl, escapeCsvCell } from './sanitize.ts';

test('getSafeUrl allows http/https and blocks dangerous schemes', () => {
  assert.equal(getSafeUrl('https://res.cloudinary.com/demo/resume.pdf'), 'https://res.cloudinary.com/demo/resume.pdf');
  assert.equal(getSafeUrl('http://example.com/cv.pdf'), 'http://example.com/cv.pdf');
  assert.equal(getSafeUrl('javascript:alert(1)'), null);
  assert.equal(getSafeUrl('JAVASCRIPT:alert(document.cookie)'), null);
  assert.equal(getSafeUrl('data:text/html,<script>alert(1)</script>'), null);
  assert.equal(getSafeUrl('vbscript:msgbox(1)'), null);
  assert.equal(getSafeUrl('file:///etc/passwd'), null);
  assert.equal(getSafeUrl(''), null);
  assert.equal(getSafeUrl(null), null);
});

test('escapeCsvCell neutralizes formula injection and escapes quotes/commas', () => {
  assert.equal(escapeCsvCell('=CMD("calc")'), `"'=CMD(""calc"")"`);
  assert.equal(escapeCsvCell('+1234'), `"'+1234"`);
  assert.equal(escapeCsvCell('-1234'), `"'-1234"`);
  assert.equal(escapeCsvCell('@SUM(A1:A2)'), `"'@SUM(A1:A2)"`);
  assert.equal(escapeCsvCell('\t=1+1'), `"'\t=1+1"`);
  assert.equal(escapeCsvCell('Python, SQL, "FastAPI"'), `"Python, SQL, ""FastAPI"""`);
  assert.equal(escapeCsvCell('Alice'), `"Alice"`);
});
