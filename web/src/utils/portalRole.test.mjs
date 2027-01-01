import test from 'node:test';
import assert from 'node:assert/strict';
import { getPortalRoleError } from './portalRole.ts';

test('recruiter portal allows RECRUITER and rejects STUDENT and admins with clear messages', () => {
  assert.equal(getPortalRoleError('recruiter', 'RECRUITER'), null);
  assert.match(
    getPortalRoleError('recruiter', 'STUDENT') ?? '',
    /Android app/i
  );
  assert.match(
    getPortalRoleError('recruiter', 'TPO_ADMIN') ?? '',
    /TPO Admin Portal/i
  );
  assert.match(
    getPortalRoleError('recruiter', 'SUPER_ADMIN') ?? '',
    /TPO Admin Portal/i
  );
});

test('admin portal allows TPO_ADMIN and SUPER_ADMIN and rejects STUDENT and RECRUITER with clear messages', () => {
  assert.equal(getPortalRoleError('admin', 'TPO_ADMIN'), null);
  assert.equal(getPortalRoleError('admin', 'SUPER_ADMIN'), null);
  assert.match(
    getPortalRoleError('admin', 'STUDENT') ?? '',
    /Android app/i
  );
  assert.match(
    getPortalRoleError('admin', 'RECRUITER') ?? '',
    /Recruiter Portal/i
  );
});
