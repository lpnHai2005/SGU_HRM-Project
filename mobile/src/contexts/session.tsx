import { createContext, useContext, useEffect, useState, useCallback, useRef, type ReactNode } from 'react';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';
import { ApiError, request } from '@/services/attendance';
import type { Profile } from '@/services/staff';
import { resetMobileGreetingSession } from '@/components/greeting-alert';

type Session = {
  token: string | null;
  ready: boolean;
  signIn: (username: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  getProfile: (refresh?: boolean) => Promise<Profile>;
};
type ProfileEntry = { token: string; data?: Profile; expiresAt: number; pending?: Promise<Profile> };
const Context = createContext<Session>(null!);
const key = 'techzone.mobile.token';
export function SessionProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(null);
  const [ready, setReady] = useState(Platform.OS === 'web');
  const profile = useRef<ProfileEntry | null>(null);
  useEffect(() => {
    if (Platform.OS === 'web') return;
    SecureStore.getItemAsync(key).then(setToken).catch(() => setToken(null)).finally(() => setReady(true));
  }, []);
  const signIn = useCallback(async (username: string, password: string) => {
    const data = await request<{ access_token: string }>('/auth/login', undefined, { username, password });
    const current = await request<Profile>('/auth/me', data.access_token);
    if (Platform.OS !== 'web') await SecureStore.setItemAsync(key, data.access_token);
    profile.current = { token: data.access_token, data: current, expiresAt: Date.now() + 15_000 };
    setToken(data.access_token);
  }, []);
  const signOut = useCallback(async () => {
    resetMobileGreetingSession();
    profile.current = null;
    setToken(null);
    if (Platform.OS !== 'web') await SecureStore.deleteItemAsync(key);
  }, []);

  const getProfile = useCallback(async (refresh = false) => {
    if (!token) throw new ApiError('Phiên đăng nhập đã hết hạn.', 401);
    let entry = profile.current;
    if (!entry || entry.token !== token) {
      entry = { token, expiresAt: 0 };
      profile.current = entry;
    }
    if (entry.pending) return entry.pending;
    if (!refresh && entry.data && entry.expiresAt > Date.now()) return entry.data;

    const current = entry;
    current.pending = request<Profile>('/auth/me', token).then(data => {
      current.data = data;
      current.expiresAt = Date.now() + 15_000;
      return data;
    }).finally(() => { current.pending = undefined; });
    return current.pending;
  }, [token]);

  return <Context.Provider value={{ token, ready, getProfile, signIn, signOut }}>{children}</Context.Provider>;
}
export const useSession = () => useContext(Context);
