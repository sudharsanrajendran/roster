/**
 * Microsoft Entra ID sign-in (MSAL). Active only when VITE_AUTH_CLIENT_ID, VITE_AUTH_TENANT_ID and
 * VITE_AUTH_API_SCOPE are set at build time; otherwise the app works exactly as before (local use).
 * Tokens stay in sessionStorage (cleared when the tab closes) and are only sent to the roster API.
 */
import {
  InteractionRequiredAuthError,
  PublicClientApplication,
  type AccountInfo,
} from '@azure/msal-browser';

const env = import.meta.env;
const clientId = String(env.VITE_AUTH_CLIENT_ID ?? '').trim();
const tenantId = String(env.VITE_AUTH_TENANT_ID ?? '').trim();
const apiScope = String(env.VITE_AUTH_API_SCOPE ?? '').trim();

export const authEnabled = Boolean(clientId && tenantId && apiScope);

const msal = authEnabled
  ? new PublicClientApplication({
      auth: {
        clientId,
        authority: `https://login.microsoftonline.com/${tenantId}`,
        // the redirect bridge page (redirect.html) must be registered as an SPA redirect URI
        redirectUri: `${window.location.origin}/redirect.html`,
        postLogoutRedirectUri: window.location.origin,
      },
      cache: { cacheLocation: 'sessionStorage' },
    })
  : null;

/** Must finish before the app renders: completes a returning sign-in and picks the account. */
export async function initAuth(): Promise<void> {
  if (!msal) return;
  await msal.initialize();
  const result = await msal.handleRedirectPromise();
  if (result?.account) msal.setActiveAccount(result.account);
  else if (!msal.getActiveAccount()) {
    const [first] = msal.getAllAccounts();
    if (first) msal.setActiveAccount(first);
  }
}

export function currentAccount(): AccountInfo | null {
  return msal?.getActiveAccount() ?? null;
}

export function signIn(): Promise<void> {
  return msal ? msal.loginRedirect({ scopes: [apiScope] }) : Promise.resolve();
}

export function signOut(): Promise<void> {
  return msal ? msal.logoutRedirect({ account: msal.getActiveAccount() ?? undefined }) : Promise.resolve();
}

/** Access token for the roster API; sends the user to Microsoft sign-in when it cannot be renewed silently. */
export async function getAccessToken(): Promise<string> {
  if (!msal) throw new Error('Sign-in is not configured.');
  const account = msal.getActiveAccount();
  if (!account) {
    await signIn();
    throw new Error('Please sign in.');
  }
  try {
    return (await msal.acquireTokenSilent({ scopes: [apiScope], account })).accessToken;
  } catch (err) {
    if (err instanceof InteractionRequiredAuthError) {
      await msal.acquireTokenRedirect({ scopes: [apiScope], account });
      throw new Error('Your sign-in has expired. Redirecting to Microsoft sign-in…');
    }
    throw err;
  }
}
