"use client"

// Desktop stub — always authenticated as local user, no auth flow.

export type User = {
    id: string;
    name: string;
    email: string;
    picture?: string;
    is_active: boolean;
    is_admin: boolean;
}

export type BasicUser = User

const LOCAL_USER: User = {
    id: "local",
    name: "Local User",
    email: "local@openpaper.app",
    is_active: true,
    is_admin: false,
}

export function useAuth() {
    return {
        user: LOCAL_USER,
        loading: false,
        logout: async () => {},
    }
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
    return <>{children}</>
}
