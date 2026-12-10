/**
 * Converts technical API, network, and database errors into clear,
 * user-friendly institutional messages without exposing endpoint URLs or internals.
 */
function formatFieldName(field) {
  return String(field || 'Field')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export const getFriendlyErrorMessage = (error, fallback = 'Something went wrong. Please try again or contact the Hostel Office.') => {
  if (!error) return fallback;

  const message = error.message || '';
  const code = error.code || '';
  const status = error.response?.status;

  // 1. Authentication & Rate-Limit Errors
  if (message.includes('Invalid login credentials') || message.includes('Invalid credentials')) {
    return 'The email or password provided is incorrect. Please verify and try again.';
  }
  if (message.includes('Email not confirmed')) {
    return 'Your institutional email address has not been verified yet.';
  }
  if (message.includes('Too many requests') || code === 'over_request_rate_limit' || status === 429) {
    return 'Too many attempts. Please wait a few minutes before trying again.';
  }

  // 2. Database Constraint Errors
  if (code === '23505') {
    if (message.includes('student_college_id_key')) return 'A student record with this College ID already exists.';
    if (message.includes('student_email_key')) return 'This email address is already registered in the system.';
    return 'A record with these details already exists.';
  }
  if (code === '23502' || code === '23503') {
    return 'A required detail is missing or invalid. Please check your entries.';
  }

  // 3. Connectivity / Timeout Errors (no raw endpoint or Axios technical strings)
  if (
    code === 'ERR_NETWORK' ||
    code === 'ECONNABORTED' ||
    message.includes('Network Error') ||
    message.includes('Failed to fetch') ||
    message.includes('NetworkError')
  ) {
    return 'Unable to reach the hostel portal service right now. Please check your connection and try again.';
  }

  // 4. HTTP Status Codes
  if (status >= 500) {
    return 'The hostel portal service is temporarily unavailable. Please try again in a moment.';
  }
  if (status === 401) {
    return 'Your session has expired. Please sign in again.';
  }
  if (status === 403) {
    const detail = error.response?.data?.detail;
    return typeof detail === 'string' && !detail.includes('http')
      ? detail
      : 'You do not have permission to perform this action.';
  }
  if (status === 404) {
    const detail = error.response?.data?.detail;
    return typeof detail === 'string' && !detail.includes('http')
      ? detail
      : 'The requested record could not be found.';
  }
  if (status === 409) {
    const detail = error.response?.data?.detail;
    return typeof detail === 'string' ? detail : 'This action conflicts with an existing record.';
  }
  if (status === 422) {
    const detail = error.response?.data?.detail;
    if (Array.isArray(detail)) {
      return detail
        .map((d) => `${formatFieldName(d.loc?.at(-1))}: ${d.msg}`)
        .join('; ');
    }
    return typeof detail === 'string' ? detail : 'Please review your entered details and try again.';
  }
  if (status === 400) {
    const detail = error.response?.data?.detail;
    return typeof detail === 'string' ? detail : 'Invalid request. Please check your inputs.';
  }

  return fallback;
};
