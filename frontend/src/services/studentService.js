import { supabase } from '../lib/supabaseClient';
import api from './api';

export const studentService = {
  /**
   * Fetches the student's unified profile (Personal + Academics + Class)
   */
  async getProfile() {
    try {
      const { data: { user } } = await supabase.auth.getUser();
      if (!user) throw new Error('Not authenticated');

      const response = await api.get('/student/profile');
      const data = response.data.data;

      const aca = Array.isArray(data.student_academics) ? data.student_academics[0] : data.student_academics;
      const cls = Array.isArray(data.class) ? data.class[0] : data.class;

      const firstName = data.first_name || user.user_metadata?.name?.split(' ')[0] || '';
      const middleName = data.middle_name || '';
      const lastName = data.last_name || user.user_metadata?.name?.split(' ').slice(1).join(' ') || '';

      const fullName = data.full_name || user.user_metadata?.name ||
        [firstName, middleName, lastName].filter(Boolean).join(' ') ||
        'Student';

      return {
        ...data,
        first_name: firstName,
        last_name: lastName,
        full_name: fullName,
        department: data.department || cls?.department || 'Not Assigned Yet',
        college_id: data.college_id || 'N/A',
        degree_program: cls?.degree_program,
        class_year: cls?.year,
        division: cls?.division,
        advisor_id: cls?.advisor_id || cls?.class_advisor?.advisor_id || null,
        advisor_name: cls?.class_advisor?.name,
        year_of_study: aca?.year_of_study,
        cgpa: aca?.cgpa,
        family_annual_income: aca?.family_annual_income,
        distance_from_college: aca?.distance_from_college,
        bpl_status: aca?.bpl_status || false,
        pwd_status: aca?.pwd_status || false,
        sc_st_status: aca?.sc_st_status || false,
      };
    } catch (error) {
      if (error.response && error.response.status === 404) {
        const { data: { user } } = await supabase.auth.getUser();
        const authName = user?.user_metadata?.name || 'Student';
        return {
          email: user?.email,
          full_name: authName,
          first_name: authName.split(' ')[0],
          last_name: authName.split(' ').slice(1).join(' '),
        };
      }
      throw error;
    }
  },

  /**
   * Updates student personal biographical information via FastAPI.
   */
  async updatePersonalInfo(_studentId, updateData) {
    const response = await api.put('/student/profile', updateData);
    return response.data;
  },

  /**
   * Updates student academic information via FastAPI.
   */
  async updateAcademics(_studentId, academicData) {
    const response = await api.put('/student/academics', academicData);
    return response.data.data;
  },

  /**
   * Fetches system configuration (academic year, application deadline, etc.)
   */
  async getSystemConfig() {
    const response = await api.get('/student/config');
    return response.data.data;
  },
};
