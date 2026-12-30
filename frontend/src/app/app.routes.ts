// The signed-out pages. Once signed in, the console takes over whatever the address is.
import { Routes } from '@angular/router';
import { PasteInvitation } from './auth/invitation';
import { Join } from './auth/join';
import { ForgotPassword, ResetPassword } from './auth/password';
import { CreateOrganization } from './auth/organization';
import { SignIn } from './auth/signin';
import { SignUp } from './auth/signup';
import { Landing } from './landing';

export const routes: Routes = [
  { path: 'signin', component: SignIn, title: 'Sign in to LangGate' },
  { path: 'signup', component: SignUp, title: 'Create your LangGate account' },
  { path: 'verify', component: CreateOrganization, title: 'Create your organization' },
  { path: 'invitation', component: PasteInvitation, title: 'Accept your invitation' },
  { path: 'join', component: Join, title: 'Join your organization' },
  { path: 'forgot', component: ForgotPassword, title: 'Forgot your password' },
  { path: 'reset', component: ResetPassword, title: 'Choose a new password' },
  { path: '', component: Landing, title: 'LangGate: agents propose, you decide' },
  { path: '**', redirectTo: '' },
];
