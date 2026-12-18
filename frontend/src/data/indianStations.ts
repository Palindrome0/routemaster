export interface StationPoint {
  code: string
  name: string
  city: string
  lat: number
  lng: number
  isMetro?: boolean
  isMajorJn?: boolean
}

export const MAJOR_STATIONS: StationPoint[] = [
  { code: 'NDLS', isMajorJn: true, name: 'New Delhi', city: 'New Delhi', lat: 28.6429, lng: 77.2191, isMetro: true },
  { code: 'MMCT', isMajorJn: true, name: 'Mumbai Central', city: 'Mumbai', lat: 18.9690, lng: 72.8193, isMetro: true },
  { code: 'HWH', isMajorJn: true, name: 'Howrah Jn', city: 'Kolkata', lat: 22.5839, lng: 88.3426, isMetro: true },
  { code: 'SBC', isMajorJn: true, name: 'KSR Bengaluru', city: 'Bengaluru', lat: 12.9781, lng: 77.5696, isMetro: true },
  { code: 'MAS', isMajorJn: true, name: 'Chennai Central', city: 'Chennai', lat: 13.0827, lng: 80.2755, isMetro: true },
  { code: 'SC', isMajorJn: true, name: 'Secunderabad Jn', city: 'Hyderabad', lat: 17.4334, lng: 78.5016, isMetro: true },
  { code: 'ADI', isMajorJn: true, name: 'Ahmedabad Jn', city: 'Ahmedabad', lat: 23.0273, lng: 72.6009, isMetro: true },
  { code: 'PUNE', isMajorJn: true, name: 'Pune Jn', city: 'Pune', lat: 18.5289, lng: 73.8744, isMetro: true },
  { code: 'ASN', isMajorJn: true, name: 'Asansol Jn', city: 'Asansol', lat: 23.6913, lng: 86.9510 },
  { code: 'DGR', name: 'Durgapur', city: 'Durgapur', lat: 23.4945, lng: 87.3168 },
  { code: 'UDL', name: 'Andal Jn', city: 'Andal', lat: 23.5831, lng: 87.1774 },
  { code: 'RNG', name: 'Raniganj', city: 'Raniganj', lat: 23.6197, lng: 87.1147 },
  { code: 'CRJ', name: 'Chittaranjan', city: 'Chittaranjan', lat: 23.8603, lng: 86.9062 },
  { code: 'DHN', isMajorJn: true, name: 'Dhanbad Jn', city: 'Dhanbad', lat: 23.7907, lng: 86.4288 },
  { code: 'MDP', name: 'Madhupur Jn', city: 'Madhupur', lat: 24.2597, lng: 86.6471 },
  { code: 'JMT', name: 'Jamtara', city: 'Jamtara', lat: 23.9614, lng: 86.8035 },
  { code: 'PRR', isMajorJn: true, name: 'Purulia Jn', city: 'Purulia', lat: 23.3372, lng: 86.3645 },
  { code: 'ADRA', isMajorJn: true, name: 'Adra Jn', city: 'Adra', lat: 23.4947, lng: 86.6787 },
  { code: 'BQA', name: 'Bankura Jn', city: 'Bankura', lat: 23.2267, lng: 87.0672 },
  { code: 'BWN', isMajorJn: true, name: 'Bardhaman Jn', city: 'Bardhaman', lat: 23.2498, lng: 87.8712 },
  { code: 'SDAH', isMajorJn: true, name: 'Sealdah', city: 'Kolkata', lat: 22.5675, lng: 88.3705 },
  { code: 'KGP', isMajorJn: true, name: 'Kharagpur Jn', city: 'Kharagpur', lat: 22.3396, lng: 87.3249 },
  { code: 'JSME', isMajorJn: true, name: 'Jasidih Jn', city: 'Deoghar', lat: 24.5137, lng: 86.6431 },
  { code: 'GAYA', isMajorJn: true, name: 'Gaya Jn', city: 'Gaya', lat: 24.8038, lng: 84.9994 },
  { code: 'PNBE', isMajorJn: true, name: 'Patna Jn', city: 'Patna', lat: 25.6036, lng: 85.1376 },
  { code: 'RNC', isMajorJn: true, name: 'Ranchi Jn', city: 'Ranchi', lat: 23.3502, lng: 85.3196 },
  { code: 'TATA', isMajorJn: true, name: 'Tatanagar Jn', city: 'Jamshedpur', lat: 22.7689, lng: 86.2007 },
  { code: 'NZM', isMajorJn: true, name: 'H. Nizamuddin', city: 'New Delhi', lat: 28.5879, lng: 77.2508 },
  { code: 'GZB', name: 'Ghaziabad Jn', city: 'Ghaziabad', lat: 28.6487, lng: 77.4295 },
  { code: 'CSMT', isMajorJn: true, name: 'Mumbai CSMT', city: 'Mumbai', lat: 18.9398, lng: 72.8355 },
  { code: 'TNA', name: 'Thane', city: 'Thane', lat: 19.1860, lng: 72.9759 },
  { code: 'JP', isMajorJn: true, name: 'Jaipur Jn', city: 'Jaipur', lat: 26.9196, lng: 75.7878 },
  { code: 'LKO', isMajorJn: true, name: 'Lucknow NR', city: 'Lucknow', lat: 26.8318, lng: 80.9191 },
  { code: 'CNB', isMajorJn: true, name: 'Kanpur Central', city: 'Kanpur', lat: 26.4547, lng: 80.3508 },
  { code: 'PRYJ', isMajorJn: true, name: 'Prayagraj Jn', city: 'Prayagraj', lat: 25.4461, lng: 81.8258 },
  { code: 'BSB', isMajorJn: true, name: 'Varanasi Jn', city: 'Varanasi', lat: 25.3268, lng: 82.9866 },
  { code: 'BPL', isMajorJn: true, name: 'Bhopal Jn', city: 'Bhopal', lat: 23.2673, lng: 77.4126 },
  { code: 'NGP', isMajorJn: true, name: 'Nagpur Jn', city: 'Nagpur', lat: 21.1528, lng: 79.0888 },
  { code: 'BBS', isMajorJn: true, name: 'Bhubaneswar', city: 'Bhubaneswar', lat: 20.2669, lng: 85.8436 },
  { code: 'GHY', isMajorJn: true, name: 'Guwahati', city: 'Guwahati', lat: 26.1818, lng: 91.7506 },
  { code: 'ST', isMajorJn: true, name: 'Surat', city: 'Surat', lat: 21.2049, lng: 72.8407 },
  { code: 'BRC', isMajorJn: true, name: 'Vadodara Jn', city: 'Vadodara', lat: 22.3107, lng: 73.1806 },
  { code: 'ASR', isMajorJn: true, name: 'Amritsar Jn', city: 'Amritsar', lat: 31.6331, lng: 74.8673 },
  { code: 'CDG', isMajorJn: true, name: 'Chandigarh', city: 'Chandigarh', lat: 30.7016, lng: 76.8228 },
  { code: 'ERS', isMajorJn: true, name: 'Ernakulam Jn', city: 'Kochi', lat: 9.9699, lng: 76.2908 },
  { code: 'MYS', isMajorJn: true, name: 'Mysuru Jn', city: 'Mysuru', lat: 12.3168, lng: 76.6461 },
  { code: 'INDB', isMajorJn: true, name: 'Indore Jn', city: 'Indore', lat: 22.7170, lng: 75.8682 },
]

export const METRO_CITIES = MAJOR_STATIONS.filter(s => s.isMetro)

export function distanceKm(lat1: number, lng1: number, lat2: number, lng2: number): number {
  const rad = Math.PI / 180
  const dLat = (lat2 - lat1) * rad
  const dLng = (lng2 - lng1) * rad
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLng / 2) ** 2
  return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a))
}

export function findNearbyStations(lat: number, lng: number, radiusKm = 100) {
  return MAJOR_STATIONS
    .map(st => ({ ...st, distKm: Math.round(distanceKm(lat, lng, st.lat, st.lng)) }))
    .filter(st => st.distKm <= radiusKm)
    .sort((a, b) => a.distKm - b.distKm)
}

export function findNearestStations(lat: number, lng: number, limit = 6) {
  return MAJOR_STATIONS
    .map(st => ({ ...st, distKm: Math.round(distanceKm(lat, lng, st.lat, st.lng)) }))
    .sort((a, b) => a.distKm - b.distKm)
    .slice(0, limit)
}

export function findNearbyMajorJunctions(lat: number, lng: number, limit = 5) {
  return MAJOR_STATIONS
    .filter(st => st.isMajorJn)
    .map(st => ({ ...st, distKm: Math.round(distanceKm(lat, lng, st.lat, st.lng)) }))
    .sort((a, b) => a.distKm - b.distKm)
    .slice(0, limit)
}
