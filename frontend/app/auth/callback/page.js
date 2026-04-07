'use client';

import { Suspense, useEffect, useRef, useState } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useAuth } from '../../context/AuthContext';

function GoogleAuthCallbackContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { completeGoogleLogin } = useAuth();
  const [message, setMessage] = useState('Finalizing Google sign-in...');
  const hasExchangedRef = useRef(false);

  useEffect(() => {
    if (hasExchangedRef.current) {
      return;
    }
    hasExchangedRef.current = true;

    const run = async () => {
      const code = searchParams.get('code');
      if (!code) {
        setMessage('Missing Google login code. Redirecting to login...');
        setTimeout(() => router.push('/login'), 1200);
        return;
      }

      const result = await completeGoogleLogin(code);
      if (result.success) {
        setMessage('Google sign-in successful. Redirecting...');
        setTimeout(() => router.push('/'), 500);
      } else {
        setMessage(result.error || 'Google sign-in failed. Redirecting to login...');
        setTimeout(() => router.push('/login'), 1600);
      }
    };

    run();
  }, [completeGoogleLogin, router, searchParams]);

  return (
    <main style={{
      minHeight: '100vh',
      display: 'grid',
      placeItems: 'center',
      background: 'var(--bg)',
      color: 'var(--ink)',
      fontFamily: 'Georgia, serif'
    }}>
      <section style={{
        border: '1px solid var(--line)',
        borderRadius: '16px',
        padding: '1.25rem 1.5rem',
        background: 'var(--paper)',
        boxShadow: '0 10px 30px rgba(0,0,0,0.14)'
      }}>
        <p style={{ margin: 0 }}>{message}</p>
      </section>
    </main>
  );
}

export default function GoogleAuthCallbackPage() {
  return (
    <Suspense fallback={<main style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', background: 'var(--bg)', color: 'var(--ink)', fontFamily: 'Georgia, serif' }}><p>Loading...</p></main>}>
      <GoogleAuthCallbackContent />
    </Suspense>
  );
}
