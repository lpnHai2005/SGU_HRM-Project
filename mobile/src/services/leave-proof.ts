import type { DocumentPickerAsset } from 'expo-document-picker';
import { File } from 'expo-file-system';
import { Platform } from 'react-native';
import { request } from './attendance';

const megabyte = 1024 * 1024;
const mimeByExtension: Record<string, string> = {
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  png: 'image/png',
  webp: 'image/webp',
  pdf: 'application/pdf',
};
export const leaveProofTypes = [...new Set(Object.values(mimeByExtension))];

export function validateLeaveProof(asset: DocumentPickerAsset, size = asset.size) {
  const extension = asset.name.split('.').pop()?.toLowerCase() || '';
  const type = mimeByExtension[extension];
  if (!type) throw new Error('Chọn tệp JPG, PNG, WebP hoặc PDF.');
  const limit = type === 'application/pdf' ? 1 : 10;
  if (size === 0) throw new Error('Tệp minh chứng đang trống.');
  if (size != null && size > limit * megabyte) throw new Error(`Tệp ${extension.toUpperCase()} tối đa ${limit} MB.`);
}

export async function uploadLeaveProof(token: string, asset: DocumentPickerAsset) {
  const file = Platform.OS === 'web' ? asset.file : new File(asset.uri);
  if (!file) throw new Error('Không đọc được tệp. Vui lòng chọn lại.');
  validateLeaveProof(asset, file.size);
  const form = new FormData();
  form.append('file', file);
  const { proof_url } = await request<{ proof_url?: string }>('/leaves/upload-proof', token, undefined, form);
  if (!proof_url || !/^https:\/\//i.test(proof_url)) throw new Error('Máy chủ chưa trả liên kết tệp hợp lệ. Vui lòng thử lại.');
  return proof_url;
}
