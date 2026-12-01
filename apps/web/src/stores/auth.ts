import { create } from "zustand";
import { getToken, setToken } from "../services/api";

interface AuthState {
  token: string | null;
  user: any | null;
  setSession: (token: string, user: any) => void;
  setUser: (u: any) => void;
  logout: () => void;
}

export const useAuth = create<AuthState>((set) => ({
  token: getToken(),
  user: null,
  setSession: (token, user) => { setToken(token); set({ token, user }); },
  setUser: (user) => set({ user }),
  logout: () => { setToken(null); set({ token: null, user: null }); },
}));
