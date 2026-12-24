import { apiService } from './api';

const API_BASE_URL = import.meta.env.VITE_API_URL
  ? `${import.meta.env.VITE_API_URL}/batch-description`
  : (import.meta.env.DEV ? 'http://localhost:8000/api/batch-description' : '/api/batch-description');

export async function validateSdpMexicoExcel(file) {
  if (!await apiService.ensureValidToken()) {
    throw new Error('Su sesión ha expirado. Por favor, inicie sesión nuevamente.');
  }
  const formData = new FormData();
  formData.append('file', file);
  const token = localStorage.getItem('access_token');
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  const response = await fetch(`${API_BASE_URL}/validate-sdp-mexico-excel/`, {
    method: 'POST',
    headers,
    body: formData,
  });
  const data = await response.json();
  if (!response.ok || !data.success) {
    throw new Error(data.message || data.errors?.join(', ') || 'Error al validar el Excel');
  }
  return data;
}

export async function downloadSdpMexicoPdf(report) {
  if (!await apiService.ensureValidToken()) {
    throw new Error('Su sesión ha expirado. Por favor, inicie sesión nuevamente.');
  }
  const token = localStorage.getItem('access_token');
  const response = await fetch(`${API_BASE_URL}/generate-sdp-mexico-pdf/`, {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${token}`,
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      numero_lote: report.numero_lote,
      results: report.results,
    }),
  });
  if (!response.ok) {
    throw new Error('No se pudo generar el PDF');
  }
  return response.blob();
}
