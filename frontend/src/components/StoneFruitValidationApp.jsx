import { useEffect, useState } from 'react';
import { ThemeProvider } from '../contexts/ThemeContext';
import { apiService } from '../services/api';
import { getCherryChinaQuota } from '../services/cherryChinaValidationService';
import Header from './Header';
import { MiniIconButton } from './CherryChinaValidationApp';
import './CherryChinaValidationApp.css';

const API_BASE_URL = import.meta.env.VITE_API_URL
  ? `${import.meta.env.VITE_API_URL}/carozo`
  : (import.meta.env.DEV ? 'http://localhost:8000/api/carozo' : '/api/carozo');

function formatDate(value) {
  const [year, month, day] = value.split('-');
  return `${day}/${month}/${year}`;
}

// CSG Aprobados puede escribir la especie con tilde o en plural.
function isSameSpecies(approvedName, sraName) {
  const normalized = approvedName.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toUpperCase();
  return normalized.includes(sraName.slice(0, 6));
}

async function request(path, options = {}) {
  if (!await apiService.ensureValidToken()) {
    throw new Error('Tu sesión venció. Inicia sesión nuevamente.');
  }
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${localStorage.getItem('access_token')}`,
    },
  });
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.message || 'No se pudo completar la consulta.');
    error.quota = data.quota;
    throw error;
  }
  return data;
}

function Content() {
  const [csgs, setCsgs] = useState([]);
  const [draft, setDraft] = useState('');
  const [editing, setEditing] = useState(null);
  const [query, setQuery] = useState(null);
  const [quota, setQuota] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const pending = loading || ['QUEUED', 'PROCESSING'].includes(query?.status);

  useEffect(() => {
    let active = true;
    getCherryChinaQuota().then((value) => {
      if (active) setQuota(value);
    }).catch((failure) => {
      if (active) setError(failure.message);
    });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!query?.query_id || !['QUEUED', 'PROCESSING'].includes(query.status)) return undefined;
    let stopped = false;
    let timer;
    const poll = async () => {
      try {
        const result = await request(`/queries/${query.query_id}/`);
        if (stopped) return;
        setQuery(result);
        setQuota(result.quota);
        setError(result.status === 'FAILED' ? result.message : '');
        if (['QUEUED', 'PROCESSING'].includes(result.status)) timer = window.setTimeout(poll, 2000);
      } catch (failure) {
        if (!stopped) {
          setError(failure.message);
          timer = window.setTimeout(poll, 5000);
        }
      }
    };
    timer = window.setTimeout(poll, 1200);
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [query?.query_id, query?.status]);

  const isValidCode = (code) => /^\d{3,12}$/.test(code);

  const addCsgs = () => {
    // Permite pegar varios códigos de una vez.
    const codes = [...new Set(draft.split(/[\s,;]+/).filter(Boolean))];
    if (!codes.length || !codes.every(isValidCode)) {
      setError('Ingrese un CSG de 3 a 12 dígitos.');
      return;
    }
    const added = codes.filter((code) => !csgs.includes(code));
    if (!added.length) {
      setError('Ese CSG ya está en la lista.');
      return;
    }
    setCsgs([...csgs, ...added]);
    setDraft('');
    setError('');
  };

  const cancelEdit = () => {
    setEditing(null);
    setError('');
  };

  const saveEdit = () => {
    const code = editing.value.trim();
    if (!isValidCode(code)) {
      setError('Ingrese un CSG de 3 a 12 dígitos.');
      return;
    }
    if (csgs.some((existing, index) => existing === code && index !== editing.index)) {
      setError('Ese CSG ya está en la lista.');
      return;
    }
    setCsgs(csgs.map((existing, index) => (index === editing.index ? code : existing)));
    cancelEdit();
  };

  const handleKey = (event, action) => {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    action();
  };

  const submit = async (event) => {
    event.preventDefault();
    if (draft.trim() || editing) {
      setError(editing ? 'Guarde o cancele la edición antes de consultar.' : 'Presione Enter o Agregar para incluir el CSG escrito.');
      return;
    }
    if (!csgs.length) {
      setError('Agregue al menos un CSG.');
      return;
    }
    setLoading(true);
    setError('');
    setQuery(null);
    try {
      const result = await request('/queries/', { method: 'POST', body: JSON.stringify({ csgs }) });
      setQuery(result);
      setQuota(result.quota);
    } catch (failure) {
      setError(failure.message);
      if (failure.quota) setQuota(failure.quota);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="app">
      <Header />
      <main className="main-container">
        <div className="content-wrapper">
          <div className="china-validation-container">
            <header className="china-validation-header">
              <span className="china-kicker">AGROSAMPLE · SAG</span>
              <h1>Validación carozos</h1>
              <p>Consulte uno o más CSG en SRA, CSG Aprobados para China, prospecciones de Lobesia, campañas de mosca de la fruta y Descolgados. Esta etapa no realiza cruces de información.</p>
            </header>
            {quota && <p className="china-quota">{quota.unlimited ? `Plan ${quota.plan} · usos ilimitados` : `Plan ${quota.plan} · ${quota.remaining} de ${quota.limit} usos disponibles`}</p>}
            <form className="china-query-form" onSubmit={submit}>
              <div className="china-code-panel">
                <header>
                  <h2>CSG a consultar</h2>
                  <span>{csgs.length}</span>
                </header>
                <div className="china-code-add-row">
                  <input
                    aria-label="Nuevo código CSG"
                    placeholder="Ingrese código CSG"
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    onKeyDown={(event) => handleKey(event, addCsgs)}
                    inputMode="numeric"
                    disabled={pending}
                  />
                  <button type="button" className="china-add-button" onClick={addCsgs} disabled={pending}>Agregar</button>
                </div>
                {csgs.length ? (
                  <ul className="china-code-list">
                    {csgs.map((code, index) => (
                      <li className="china-code-item" key={code}>
                        {editing?.index === index ? (
                          <input
                            aria-label={`Editar CSG ${index + 1}`}
                            value={editing.value}
                            onChange={(event) => setEditing({ index, value: event.target.value })}
                            onKeyDown={(event) => handleKey(event, saveEdit)}
                            inputMode="numeric"
                            autoFocus
                          />
                        ) : <strong>{code}</strong>}
                        <div className="china-code-actions">
                          {editing?.index === index ? (
                            <>
                              <MiniIconButton label={`Guardar CSG ${index + 1}`} icon="save" onClick={saveEdit} disabled={pending} />
                              <MiniIconButton label="Cancelar edición" icon="cancel" onClick={cancelEdit} />
                            </>
                          ) : (
                            <>
                              <MiniIconButton label={`Editar CSG ${code}`} icon="edit" onClick={() => { setEditing({ index, value: code }); setError(''); }} disabled={pending} />
                              <MiniIconButton label={`Eliminar CSG ${code}`} icon="delete" onClick={() => { setCsgs(csgs.filter((existing) => existing !== code)); cancelEdit(); }} disabled={pending} />
                            </>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                ) : <p className="china-empty-list">Aún no hay CSG agregados.</p>}
              </div>
              <div className="china-submit-row"><button type="submit" disabled={pending}>{pending ? 'Consultando fuentes…' : 'Consultar fuentes'}</button></div>
            </form>
            {error && <div className="china-error" role="alert">{error}</div>}
            {pending && <p role="status">La consulta está en proceso; mantenga esta pantalla abierta.</p>}
            {query?.status === 'COMPLETED' && (
              <section className="china-report" aria-live="polite">
                <h2>Resultados por CSG</h2>
                <div className="china-results-grid">
                  {query.results.map((result) => (
                    <section className="china-result-card stone-card" key={result.code}>
                      <h3>CSG {result.code}</h3>
                      <section className="stone-source">
                      <h4>SRA</h4>
                      {!result.found ? <p>No encontrado en SRA.</p> : (
                        <>
                          <p><strong>Estado:</strong> {result.active === true ? 'Activo' : result.active === false ? 'Inactivo' : 'No verificado'}</p>
                          <p><strong>Comuna:</strong> {result.commune || 'No verificada'}</p>
                          <p><strong>Provincia:</strong> {result.province || 'No verificada'}</p>
                          {!result.species.length && <p>No se encontraron especies de carozo.</p>}
                          {result.species.map((name) => (
                            <p key={name}><strong>{name}:</strong> {result.varieties[name]?.join(', ') || 'Variedades no informadas'}</p>
                          ))}
                        </>
                      )}
                      </section>
                      <section className="stone-source">
                      <h4>China · CSG Aprobados</h4>
                      {!result.china_approved || result.china_approved.status === 'unavailable' ? (
                        <p>No verificado: no fue posible consultar CSG Aprobados.</p>
                      ) : result.china_approved.status === 'not_found' ? (
                        <p>No figura en CSG Aprobados.</p>
                      ) : (
                        <>
                          {result.china_approved.species.map((species) => (
                            <p key={species.name}><strong>{species.name}:</strong> Figura en CSG Aprobados · {species.varieties.join(', ') || 'Variedades no informadas'}</p>
                          ))}
                          {result.species
                            .filter((name) => !result.china_approved.species.some((species) => isSameSpecies(species.name, name)))
                            .map((name) => <p key={name}><strong>{name}:</strong> No figura en CSG Aprobados.</p>)}
                        </>
                      )}
                      </section>
                      <section className="stone-source">
                      <h4>Prospecciones de Lobesia</h4>
                      {!result.lobesia || result.lobesia.status === 'unavailable' ? (
                        <p>No verificado: no fue posible consultar las prospecciones.</p>
                      ) : result.lobesia.status === 'not_found' ? (
                        <p>Sin registros de ciruela, durazno o nectarín.</p>
                      ) : result.lobesia.species.map((species) => (
                        <div key={species.name} className="china-detail-list">
                          <strong>{species.name} · {species.valid ? 'Válida' : 'No válida'}</strong>
                          <div>Última visita: {formatDate(species.visit_date)} · Vigente hasta: {formatDate(species.expires_on)} inclusive</div>
                          <div>{species.date_status === 'valid' ? 'Fecha vigente' : species.date_status === 'future' ? 'Visita con fecha futura' : 'Fecha vencida'}</div>
                          {species.records.map((record, index) => (
                            <div key={index}>
                              Variedades: {record.varieties || 'No informadas'} · Resultado: {record.result || 'No informado'}
                            </div>
                          ))}
                        </div>
                      ))}
                      </section>
                      <section className="stone-source">
                      <h4>Campañas de mosca de la fruta</h4>
                      {!result.fruit_fly || result.fruit_fly.status === 'unavailable' ? (
                        <p>No verificado: no fue posible consultar las campañas.</p>
                      ) : (
                        <>
                          <p>{result.fruit_fly.status === 'current' ? 'Con campaña vigente' : result.fruit_fly.status === 'not_current' ? 'Sin campaña vigente' : 'Vigencia no verificada'}</p>
                          {result.fruit_fly.countries.map((item, index) => (
                            <div key={index}>{item.country || 'País no informado'} · {item.current === true ? 'Vigente' : item.current === false ? 'No vigente' : 'Vigencia no verificada'}</div>
                          ))}
                        </>
                      )}
                      </section>
                      <section className="stone-source">
                      <h4>Descolgados</h4>
                      {!result.exclusions || result.exclusions.status === 'unavailable' ? (
                        <p>No verificado: no fue posible consultar Descolgados.</p>
                      ) : result.exclusions.status === 'not_found' ? (
                        <p>Sin registros de ciruela, durazno o nectarín en Descolgados.</p>
                      ) : result.exclusions.exclusions.map((item, index) => (
                        <div key={index} className="china-detail-list">
                          <strong>{item.species || 'Especie no informada'} · {item.variety || 'Variedad no informada'}</strong>
                          <div>País a descolgar: {item.target_country || 'No informado'}</div>
                          <div>Tipo de exclusión: {item.exclusion_type || 'No informado'}</div>
                        </div>
                      ))}
                      </section>
                    </section>
                  ))}
                </div>
              </section>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}

export default function StoneFruitValidationApp() {
  return <ThemeProvider><Content /></ThemeProvider>;
}
