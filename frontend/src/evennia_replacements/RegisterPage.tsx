import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { useRegister, useRegistrationStatus, useUsernameAvailable } from './queries';
import { SITE_NAME } from '@/config';
import { Input } from '@/components/ui/input';
import { SubmitButton } from '@/components/SubmitButton';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { useForm } from 'react-hook-form';
import { fetchSocialProviders, initiateSocialLogin } from './api';

type FormValues = {
  username: string;
  email: string;
  password1: string;
  password2: string;
  invite_token: string;
};

export function RegisterPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const inviteFromLink = searchParams.get('invite') ?? '';

  const {
    register,
    handleSubmit,
    watch,
    formState: { errors },
  } = useForm<FormValues>({
    mode: 'onChange',
    defaultValues: { invite_token: inviteFromLink },
  });

  // Sign-up itself refuses a taken name, so a lookup that fails or is still running never stops
  // the form (#5692).
  const { isTaken: usernameTaken, isChecking } = useUsernameAvailable(watch('username'));

  // Registration is closed by default (#3054) — the notice below only shows on an
  // explicit `open: false` with no invite link, never while this is still loading.
  const { data: registrationStatus } = useRegistrationStatus();
  const registrationClosedWithNoInvite = registrationStatus?.open === false && !inviteFromLink;

  // Fetch available social auth providers
  const { data: providers = [] } = useQuery({
    queryKey: ['socialProviders'],
    queryFn: fetchSocialProviders,
  });

  const handleSocialSignup = (providerId: string) => {
    initiateSocialLogin(providerId, 'login');
  };

  const mutation = useRegister((result, email) => {
    if (result.emailVerificationRequired) {
      // Show success message with email verification instructions
      navigate('/register/verify-email', { state: { email } });
    } else {
      // User is logged in, go to home
      navigate('/');
    }
  });
  const onSubmit = handleSubmit((data) => {
    if (usernameTaken) return;
    // Transform form data to API format
    const apiData: {
      username: string;
      email: string;
      password: string;
      inviteToken?: string;
    } = {
      username: data.username,
      email: data.email,
      password: data.password1, // Send single password field
    };
    if (data.invite_token) {
      apiData.inviteToken = data.invite_token;
    }
    mutation.mutate(apiData);
  });

  if (registrationClosedWithNoInvite) {
    return (
      <div className="mx-auto max-w-sm">
        <h1 className="mb-6 text-2xl font-bold">Register for {SITE_NAME}</h1>
        <p className="text-muted-foreground">
          Registration is invite-only right now. If a staff member sent you a link, use it to sign
          up — otherwise, check back later.
        </p>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-sm">
      <h1 className="mb-6 text-2xl font-bold">Register for {SITE_NAME}</h1>
      <form onSubmit={onSubmit} className="space-y-4">
        <p className="text-sm text-muted-foreground">
          Enter your username, email and password, then confirm your password. Any fields that need
          attention will be explained below.
        </p>
        <div className="space-y-1">
          <Label htmlFor="username">Username</Label>
          <Input
            id="username"
            placeholder="Username"
            {...register('username', { required: 'Username is required' })}
          />
          {(errors.username || usernameTaken) && (
            <p className="text-sm text-red-700 dark:text-red-400">
              {errors.username?.message ?? 'Username already taken'}
            </p>
          )}
        </div>
        <div className="space-y-1">
          <Label htmlFor="email">Email</Label>
          <Input
            id="email"
            placeholder="Email"
            type="email"
            {...register('email', { required: 'Email is required' })}
          />
          {errors.email && (
            <p className="text-sm text-red-700 dark:text-red-400">{errors.email.message}</p>
          )}
        </div>
        <div className="space-y-1">
          <Label htmlFor="invite_token">Invite Code</Label>
          <Input id="invite_token" placeholder="Invite Code" {...register('invite_token')} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="password1">Password</Label>
          <Input
            id="password1"
            type="password"
            placeholder="Password"
            {...register('password1', {
              required: 'Password is required',
              deps: ['password2'],
            })}
          />
          {errors.password1 && (
            <p className="text-sm text-red-700 dark:text-red-400">{errors.password1.message}</p>
          )}
          <p className="text-xs text-muted-foreground">
            At least 8 characters, not entirely numeric, and not a commonly used password.
          </p>
        </div>
        <div className="space-y-1">
          <Label htmlFor="password2">Confirm Password</Label>
          <Input
            id="password2"
            type="password"
            placeholder="Confirm Password"
            {...register('password2', {
              required: 'Password confirmation is required',
              validate: (value, formValues) =>
                value === formValues.password1 || 'Passwords must match',
            })}
          />
          {errors.password2 && (
            <p className="text-sm text-red-700 dark:text-red-400">{errors.password2.message}</p>
          )}
        </div>
        {isChecking && (
          <p role="status" className="text-sm text-muted-foreground">
            Checking your details...
          </p>
        )}
        <SubmitButton className="w-full" isLoading={mutation.isPending}>
          Register
        </SubmitButton>
      </form>
      {mutation.isError && (
        <p className="mt-4 text-red-700 dark:text-red-400">
          {mutation.error instanceof Error && mutation.error.message
            ? mutation.error.message
            : 'Registration failed. Please try again.'}
        </p>
      )}
      {providers.length > 0 && (
        <div className="mt-6 space-y-2">
          <div className="relative">
            <div className="absolute inset-0 flex items-center">
              <span className="w-full border-t" />
            </div>
            <div className="relative flex justify-center text-xs uppercase">
              <span className="bg-background px-2 text-muted-foreground">Or continue with</span>
            </div>
          </div>
          {providers.map((provider) => (
            <Button
              key={provider.id}
              variant="outline"
              className="w-full"
              onClick={() => handleSocialSignup(provider.id)}
            >
              Sign up with {provider.name}
            </Button>
          ))}
        </div>
      )}
    </div>
  );
}
