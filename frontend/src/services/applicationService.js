import api from './api';
import { supabase } from '../lib/supabaseClient';
import { studentService } from './studentService';

export const applicationService = {
  /**
   * Calculates merit score from income and distance only (0 - 100 scale).
   */
  calculateMeritScore(income, distance) {
    const incomePoints = Math.max(0, 50 - (income / 100000) * 5);
    const distancePoints = Math.min(50, (distance / 500) * 50);
    return parseFloat((incomePoints + distancePoints).toFixed(2));
  },

  /**
   * Uploads a single file via the backend document API (which validates MIME, size, and magic bytes)
   * or falls back to validated storage upload, returning `{ path, docType }`.
   */
  async uploadDocument(authUid, fieldName, file, docTypeOverride = null) {
    const allowedTypes = ['application/pdf', 'image/jpeg', 'image/png', 'image/jpg', 'image/webp'];
    if (!allowedTypes.includes(file.type)) {
      throw new Error(`Invalid file type for ${fieldName}. Only PDF, JPG, PNG, and WEBP files are allowed.`);
    }
    if (file.size > 5 * 1024 * 1024) {
      throw new Error(`File for ${fieldName} exceeds the 5 MB size limit.`);
    }

    const docType = docTypeOverride || fieldName;
    const formData = new FormData();
    formData.append('document_type', docType);
    formData.append('file', file);

    const response = await api.post('/document/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    const saved = response.data?.data;
    return { path: saved?.file_path || `${authUid}/${fieldName}`, docType };
  },

  async _uploadAttachedDocuments(authUid, applicationData) {
    const docTypeMap = {
      income_certificate: 'Income_Certificate',
      residential_certificate: 'Distance_Proof',
      pwd_certificate: 'PWD_Certificate',
      bpl_certificate: 'BPL_Certificate',
      sc_st_certificate: 'Caste_Certificate',
    };

    const uploadTasks = [];
    for (const [field, mappedType] of Object.entries(docTypeMap)) {
      const files = applicationData[field];
      if (files && files.length > 0) {
        uploadTasks.push(this.uploadDocument(authUid, field, files[0], mappedType));
      }
    }

    const dynamicCerts = applicationData.dynamic_certificates || {};
    for (const [code, file] of Object.entries(dynamicCerts)) {
      if (file) {
        uploadTasks.push(this.uploadDocument(authUid, `cat_${code.toLowerCase()}`, file, `Category_${code}`));
      }
    }

    return Promise.all(uploadTasks);
  },

  /**
   * Submits a new hostel application for the current student.
   */
  async submitApplication(applicationData) {
    const { data: { user } } = await supabase.auth.getUser();
    if (!user) throw new Error('Not authenticated');

    const student = await studentService.getProfile();
    if (!student.student_id) {
      throw new Error('Student profile not found. Please update your profile first.');
    }

    const uploadedDocs = await this._uploadAttachedDocuments(user.id, applicationData);

    const response = await api.post('/application', {
      academic_year: applicationData.academic_year,
      family_annual_income: applicationData.family_annual_income,
      distance_from_college: applicationData.distance_from_college,
      bpl_status: applicationData.bpl_status || false,
      pwd_status: applicationData.pwd_status || false,
      sc_st_status: applicationData.sc_st_status || false,
      home_address: applicationData.home_address,
      guardian_name: applicationData.guardian_name,
      guardian_contact: applicationData.guardian_contact,
      selected_category_ids: applicationData.selected_category_ids || [],
      documents: uploadedDocs,
    });

    return response.data.data;
  },

  /**
   * Re-submits a pending or returned application with updated data.
   */
  async updateApplication(_applicationId, applicationData) {
    const { data: { user } } = await supabase.auth.getUser();
    if (!user) throw new Error('Not authenticated');

    const uploadedDocs = await this._uploadAttachedDocuments(user.id, applicationData);

    const response = await api.put('/application/my', {
      academic_year: applicationData.academic_year,
      family_annual_income: applicationData.family_annual_income,
      distance_from_college: applicationData.distance_from_college,
      bpl_status: applicationData.bpl_status || false,
      pwd_status: applicationData.pwd_status || false,
      sc_st_status: applicationData.sc_st_status || false,
      home_address: applicationData.home_address,
      guardian_name: applicationData.guardian_name,
      guardian_contact: applicationData.guardian_contact,
      selected_category_ids: applicationData.selected_category_ids || [],
      documents: uploadedDocs.length > 0 ? uploadedDocs : undefined,
    });

    return response.data.data;
  },

  /**
   * Retrieves the current student's application for the current academic year.
   */
  async getMyApplication() {
    try {
      const response = await api.get('/application/my');
      return response.data.data;
    } catch (err) {
      if (err.response?.status === 404) return null;
      throw err;
    }
  },

  /**
   * Retrieves the student's application via the authenticated backend API.
   */
  async getApplicationDashboard() {
    const app = await this.getMyApplication();
    return app ? [app] : [];
  },
};
