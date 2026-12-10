import axios from 'axios';
import { supabase } from '../lib/supabaseClient';

const rawBaseURL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:5000';
const sanitizedBase = rawBaseURL.replace(/\/api\/v1\/?$/, '').replace(/\/$/, '');
const baseURL = `${sanitizedBase}/api/v1`;

const api = axios.create({
  baseURL,
  headers: { 'Content-Type': 'application/json' },
});

// Inject the active Supabase access token on outgoing requests
api.interceptors.request.use(
  async (config) => {
    try {
      const { data: { session }, error } = await supabase.auth.getSession();
      if (error) throw error;
      if (session?.access_token) {
        config.headers.Authorization = `Bearer ${session.access_token}`;
      }
    } catch {
      // Let the response interceptor handle unauthenticated calls gracefully
    }
    return config;
  },
  (error) => Promise.reject(error)
);

// Handle expired/unauthorized sessions cleanly without leaking technical details
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    if (error.response?.status === 401) {
      await supabase.auth.signOut();
      if (typeof window !== 'undefined' && !window.location.pathname.includes('/login')) {
        window.location.href = '/login?expired=true';
      }
    }
    return Promise.reject(error);
  }
);

export default api;
