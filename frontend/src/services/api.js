import axios from 'axios';
export const api = axios.create({ baseURL: import.meta.env.VITE_API_BASE_URL || '/api', timeout: 30000 });
export const get = async (path, config) => (await api.get(path, config)).data;
export const post = async (path, data, config) => (await api.post(path, data, config)).data;
export function apiErrorMessage(error, fallback) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail.map((item) => typeof item?.msg === 'string' ? item.msg : '').filter(Boolean);
    if (messages.length) return messages.join('; ');
  }
  if (!error?.response) {
    return 'Could not reach the local WattWise API. Make sure FastAPI is running and that the Vite API proxy points to its port (default 8001).';
  }
  if (error.response.status >= 500) {
    return typeof error.response.data === 'string' && error.response.data.trim()
      ? error.response.data
      : 'The local API failed while processing this request. Check the FastAPI terminal for details.';
  }
  return fallback;
}
