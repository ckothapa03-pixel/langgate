// The signed-out pages. Once signed in, the console takes over whatever the address is.
import { Routes } from '@angular/router';
import { PasteInvitation } from './auth/invitation';
import { Join } from './auth/join';
import { CreateOrganization } from './auth/organization';
import { SignIn } from './auth/signin';
import { SignUp } from './auth/signup';

export const routes: Routes = [
  { path: 'signin', component: SignIn, title: 'Sign in to LangGate' },
  { path: 'signup', component: SignUp, title: 'Create your LangGate account' },
  { path: 'verify', component: CreateOrganization, title: 'Create your organization' },
  { path: 'invitation', component: PasteInvitation, title: 'Accept your invitation' },
  { path: 'join', component: Join, title: 'Join your organization' },
  { path: '', component: SignIn, title: 'LangGate' },
  { path: '**', redirectTo: '' },
];
