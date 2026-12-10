import { createContext, useContext, useState, useEffect } from 'react';
import { supabase } from '../lib/supabaseClient';
import api from '../services/api';
import { useQueryClient } from '@tanstack/react-query';

const AuthContext = createContext(null);

async function fetchVerifiedRole(session) {
  if (!session?.access_token) return null;
  try {
    const { data } = await api.get('/auth/me', {
      headers: { Authorization: `Bearer ${session.access_token}` },
    });
    return data?.data?.role || session.user?.app_metadata?.role || 'student';
  } catch {
    return session.user?.app_metadata?.role || session.user?.user_metadata?.role || 'student';
  }
}

export function AuthProvider({ children }) {
  const qc = useQueryClient();
  const [user, setUser] = useState(null);
  const [userRole, setUserRole] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;

    const getInitialSession = async () => {
      try {
        const { data: { session }, error } = await supabase.auth.getSession();
        if (error) throw error;

        if (session && active) {
          const role = await fetchVerifiedRole(session);
          if (active) {
            setUser(session.user);
            setUserRole(role);
          }
        }
      } catch {
        await supabase.auth.signOut();
        if (active) {
          setUser(null);
          setUserRole(null);
        }
      } finally {
        if (active) setLoading(false);
      }
    };

    getInitialSession();

    const { data: { subscription } } = supabase.auth.onAuthStateChange(async (_event, session) => {
      if (session) {
        const role = await fetchVerifiedRole(session);
        if (active) {
          setUser(session.user);
          setUserRole(role);
        }
      } else if (active) {
        setUser(null);
        setUserRole(null);
      }
      if (active) setLoading(false);
    });

    return () => {
      active = false;
      subscription.unsubscribe();
    };
  }, []);

  const signInAs = async (email, password) => {
    setLoading(true);
    const { data, error } = await supabase.auth.signInWithPassword({
      email,
      password,
    });

    if (error) {
      setLoading(false);
      throw error;
    }

    const verifiedRole = await fetchVerifiedRole(data.session);
    setUser(data.user);
    setUserRole(verifiedRole);
    setLoading(false);
    return { ...data, verifiedRole };
  };

  const signOut = async () => {
    setLoading(true);
    await supabase.auth.signOut();
    qc.clear();
    setUser(null);
    setUserRole(null);
    setLoading(false);
  };

  const sendPasswordResetEmail = async (email) => {
    const { data } = await api.post('/auth/request-reset', { email });
    return data;
  };

  const updatePassword = async (newPassword) => {
    const { error } = await supabase.auth.updateUser({ password: newPassword });
    if (error) throw error;
  };

  const getRedirectPath = (role) => {
    const paths = {
      admin: '/admin/dashboard',
      advisor: '/advisor/dashboard',
      student: '/student/dashboard',
      warden: '/warden/dashboard',
    };
    return paths[role] || '/login';
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        userRole,
        loading,
        signInAs,
        signOut,
        getRedirectPath,
        sendPasswordResetEmail,
        updatePassword,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export const useAuth = () => useContext(AuthContext);
