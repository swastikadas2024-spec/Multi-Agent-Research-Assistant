'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { useAuth } from '../context/AuthContext';
import { API_BASE } from '../lib/config';
import styles from './auth.module.css';

export default function SignupPage() {
  const router = useRouter();
  const { register, isLoading, error: authError } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [phone, setPhone] = useState('');
  const [error, setError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [step, setStep] = useState(1); // 1: basic info, 2: phone verification

  const handleGoogleSignup = async () => {
    setError('');
    const statusResponse = await fetch(`${API_BASE}/auth/google/status`);
    const statusData = await statusResponse.json();
    if (!statusData.configured) {
      setError('Google sign-in is not configured yet. Add GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in backend .env.');
      return;
    }
    window.location.href = `${API_BASE}/auth/google/login`;
  };

  const handleBasicSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setIsSubmitting(true);

    // Validation
    if (!email || !password || !confirmPassword) {
      setError('Please fill in email and password');
      setIsSubmitting(false);
      return;
    }

    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      setError('Please enter a valid email');
      setIsSubmitting(false);
      return;
    }

    if (password.length < 8) {
      setError('Password must be at least 8 characters');
      setIsSubmitting(false);
      return;
    }

    if (password !== confirmPassword) {
      setError('Passwords do not match');
      setIsSubmitting(false);
      return;
    }

    const result = await register(email, password, phone || null);
    if (result.success) {
      if (phone) {
        setStep(2); // Go to phone verification step
      } else {
        router.push('/');
      }
    } else {
      setError(result.error);
    }
    setIsSubmitting(false);
  };

  return (
    <div className={styles.authContainer}>
      <div className={styles.authCard}>
        <h1 className={styles.title}>Create Account</h1>
        <p className={styles.subtitle}>Join to start your research journey</p>

        {step === 1 ? (
          <form onSubmit={handleBasicSubmit} className={styles.form}>
            {(error || authError) && (
              <div className={styles.errorMessage}>
                {error || authError}
              </div>
            )}

            <div className={styles.formGroup}>
              <label htmlFor="email">Email</label>
              <input
                id="email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="your@email.com"
                disabled={isSubmitting || isLoading}
              />
            </div>

            <div className={styles.formGroup}>
              <label htmlFor="phone">Phone (optional)</label>
              <input
                id="phone"
                type="tel"
                value={phone}
                onChange={(e) => setPhone(e.target.value)}
                placeholder="+1 (555) 123-4567"
                disabled={isSubmitting || isLoading}
              />
            </div>

            <div className={styles.formGroup}>
              <label htmlFor="password">Password</label>
              <input
                id="password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                disabled={isSubmitting || isLoading}
              />
              <small>Must be at least 8 characters</small>
            </div>

            <div className={styles.formGroup}>
              <label htmlFor="confirmPassword">Confirm Password</label>
              <input
                id="confirmPassword"
                type="password"
                value={confirmPassword}
                onChange={(e) => setConfirmPassword(e.target.value)}
                placeholder="••••••••"
                disabled={isSubmitting || isLoading}
              />
            </div>

            <button
              type="submit"
              className={styles.submitBtn}
              disabled={isSubmitting || isLoading}
            >
              {isSubmitting || isLoading ? 'Creating Account...' : 'Create Account'}
            </button>
          </form>
        ) : (
          <div className={styles.verificationStep}>
            <p className={styles.verificationText}>
              A verification code has been sent to {phone}
            </p>
            <p className={styles.verificationSubtext}>
              (In demo mode, use code: 123456)
            </p>
            <div className={styles.formGroup}>
              <label htmlFor="code">Verification Code</label>
              <input
                id="code"
                type="text"
                placeholder="Enter 6-digit code"
                maxLength="6"
              />
            </div>
            <button className={styles.submitBtn}>Verify Phone</button>
            <button 
              className={styles.skipBtn}
              onClick={() => router.push('/')}
            >
              Skip for now
            </button>
          </div>
        )}

        <div className={styles.divider}>or</div>

        <button
          className={styles.googleBtn}
          disabled={isSubmitting || isLoading}
          onClick={handleGoogleSignup}
          type="button"
        >
          <span>Sign up with Google</span>
        </button>

        <p className={styles.footerText}>
          Already have an account?{' '}
          <Link href="/login" className={styles.link}>
            Sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
