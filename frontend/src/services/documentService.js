import api from './api';
import { supabase } from '../lib/supabaseClient';

export const documentService = {
  /**
   * Uploads a file through the validated FastAPI document upload endpoint.
   */
  async uploadDocument(file, documentType) {
    const formData = new FormData();
    formData.append('document_type', documentType);
    formData.append('file', file);

    const response = await api.post('/document/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data.data;
  },

  /**
   * Fetches all documents for the authenticated student.
   */
  async getMyDocuments() {
    const response = await api.get('/document/my');
    return response.data.data || [];
  },

  /**
   * Generates a short-lived signed URL for a private document.
   */
  async getDocumentPreviewUrl(filePath) {
    const { data, error } = await supabase.storage
      .from('student-documents')
      .createSignedUrl(filePath, 60);

    if (error) throw error;
    return data.signedUrl;
  },
};
