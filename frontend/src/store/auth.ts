import { create } from "zustand";
import { persist } from "zustand/middleware";
import { setToken, clearToken } from "@/lib/api";
import type { User } from "@/types";

interface AuthState {
  user: User | null;
  token: string | null;
  setAuth: (user: User, token: string) => void;
  logout: () => void;
  isAuthenticated: () => boolean;
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      user: null,
      token: null,

      setAuth: (user, token) => {
        setToken(token);  // sets localStorage + cookie
        set({ user, token });
      },

      logout: () => {
        clearToken();     // clears localStorage + cookie
        set({ user: null, token: null });
      },

      isAuthenticated: () => !!get().token,
    }),
    {
      name: "vc-auth",
      partialize: (state) => ({ user: state.user, token: state.token }),
      // Re-sync cookie whenever store is rehydrated from localStorage
      onRehydrateStorage: () => (state) => {
        if (state?.token) {
          setToken(state.token);
        }
      },
    }
  )
);
