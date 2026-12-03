// Only aliased by the standalone preview Vite configuration.
export const identity = { tokenParsed: { name: '林叙' } }
export async function accessToken() { return 'preview' }
export async function signOut() { window.location.reload() }
