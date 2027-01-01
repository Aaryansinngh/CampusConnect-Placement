import type { UserRole } from '../types';

export type WebPortal = 'recruiter' | 'admin';

export function getPortalRoleError(
  portal: WebPortal,
  role: UserRole | string | null | undefined
): string | null {
  if (role === 'STUDENT') {
    return 'Students should sign in using the CampusConnect Android app.';
  }

  if (portal === 'recruiter') {
    if (role === 'RECRUITER') {
      return null;
    }
    if (role === 'TPO_ADMIN' || role === 'SUPER_ADMIN') {
      return 'University administrators should sign in using the TPO Admin Portal (/admin/login).';
    }
    return 'This account does not have Recruiter Portal access.';
  }

  if (role === 'TPO_ADMIN' || role === 'SUPER_ADMIN') {
    return null;
  }
  if (role === 'RECRUITER') {
    return 'Corporate recruiters should sign in using the Recruiter Portal (/recruiter/login).';
  }
  return 'This account does not have TPO Admin Portal access.';
}
