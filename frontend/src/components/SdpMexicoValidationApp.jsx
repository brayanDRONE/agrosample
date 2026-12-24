import { useRef, useState } from 'react';
import { ThemeProvider } from '../contexts/ThemeContext';
import Header from './Header';
import { validateSdpMexicoExcel, downloadSdpMexicoPdf } from '../services/sdpMexicoValidationService';
import './SdpValidationApp.css';

function SdpMexicoValidationAppContent() {
  const fileInputRef = useRef(null);
  const [file, setFile] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [report, setReport] = useState(null);

  const handleFileChange = (event) => {
    setFile(event.target.files?.[0] || null);
    setReport(null);
    setError(null);
    event.target.value = '';
  };

  const handleNewValidation = () => {
    setFile(null);
    setReport(null);
    setError(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleSubmit = async (event) => {
    event.preventDefault();
    if (!file) {
      setError('Seleccione un archivo Excel para comenzar');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      setReport(await validateSdpMexicoExcel(file));
    } catch (requestError) {
      setError(requestError.message || 'No se pudo procesar el archivo Excel');
    } finally {
      setLoading(false);
    }
  };

  const handleCategoryChange = (index, category) => {
    setReport((current) => ({
      ...current,
      results: current.results.map((result, resultIndex) =>
        resultIndex === index ? { ...result, categoria: category } : result
      ),
    }));
  };

  const handleDownload = async () => {
    setError(null);
    try {
      const blob = await downloadSdpMexicoPdf(report);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'validacion_sdp_mexico.pdf';
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (downloadError) {
      setError(downloadError.message || 'No se pudo descargar el PDF');
    }
  };

  return (
    <div className="app">
      <Header />
      <main className="main-container">
        <div className="content-wrapper">
          <div className="sdp-validation-container">
            <div className="sdp-validation-header">
              <span className="sdp-kicker">SAG-MEXICO</span>
              <h1>Validación de SDP México</h1>
              <p>Cargue el Excel para comparar la variedad agronómica con las variedades registradas en SAG México.</p>
            </div>

            <form className="sdp-upload-panel" onSubmit={handleSubmit}>
              <label htmlFor="sdp-mexico-excel-file">Archivo Excel</label>
              <div className="sdp-upload-row">
                <input
                  ref={fileInputRef}
                  id="sdp-mexico-excel-file"
                  className="sdp-file-input"
                  type="file"
                  accept=".xlsx,.xlsm"
                  onChange={handleFileChange}
                />
                <label className="sdp-file-picker" htmlFor="sdp-mexico-excel-file">
                  <span className="sdp-file-picker-icon">↑</span>
                  <span>Seleccionar Excel</span>
                </label>
                <button type="submit" disabled={loading || !file}>
                  {loading ? 'Validando...' : 'Validar SDP México'}
                </button>
              </div>
              <span className="sdp-file-name">{file ? file.name : 'Formatos aceptados: .xlsx y .xlsm - Fecha y cajas incluidas'}</span>
            </form>

            {error && <div className="sdp-error" role="alert">{error}</div>}

            {report && (
              <section className="sdp-report" aria-live="polite">
                <div className="sdp-report-heading">
                  <div>
                    <span className="sdp-kicker">Resultado consolidado</span>
                    <h2>Resumen de validación México</h2>
                  </div>
                  <div className="sdp-report-actions">
                    <button type="button" className="sdp-new-validation" onClick={handleNewValidation}>Nueva validación</button>
                    <button type="button" className="sdp-download" onClick={handleDownload}>Descargar PDF</button>
                  </div>
                </div>

                <div className="sdp-summary-grid">
                  <div><strong>{report.summary.total}</strong><span>Registros</span></div>
                  <div>
                    <strong>{report.results.reduce((total, result) => total + result.cajas, 0)}</strong>
                    <span>Total de cajas</span>
                  </div>
                </div>

                <div className="sdp-table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>CSG</th>
                        <th>SDP</th>
                        <th>Provincia Excel</th>
                        <th>Comuna Excel</th>
                        <th>Variedad Agronómica</th>
                        <th>Variedad Comercial</th>
                        <th>Variedad Registro</th>
                        <th>Categoría</th>
                        <th>Fecha</th>
                        <th>Cajas</th>
                      </tr>
                    </thead>
                    <tbody>
                      {report.results.map((result, index) => (
                        <tr key={`${result.sdp}-${result.fecha || ''}-${index}`}>
                          <td>{result.csg}</td>
                          <td>{result.sdp}</td>
                          <td>{result.provincia}</td>
                          <td>{result.comuna}</td>
                          <td>{result.variedad_agronomica || '-'}</td>
                          <td>{result.variedad_comercial}</td>
                          <td>
                            {result.datos_sag?.variedad || '-'}
                            {result.comparacion?.variedad_agronomica === false && (
                              <div>
                                <span className="sdp-status invalid">Variedad no coincide</span>
                                <div>{result.diferencias.find((difference) => difference.startsWith('Variedad no coincide'))}</div>
                              </div>
                            )}
                          </td>
                          <td>
                            <input
                              type="text"
                              value={result.categoria || ''}
                              onChange={(event) => handleCategoryChange(index, event.target.value)}
                              aria-label={`Categoria SDP ${result.sdp}`}
                              style={{ minWidth: '90px' }}
                            />
                          </td>
                          <td>{result.fecha || '-'}</td>
                          <td>{result.cajas ?? '-'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}

function SdpMexicoValidationApp() {
  return (
    <ThemeProvider>
      <SdpMexicoValidationAppContent />
    </ThemeProvider>
  );
}

export default SdpMexicoValidationApp;
